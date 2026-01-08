from django.core.management.base import BaseCommand
from django.db.models import Avg, Sum
from app_analise.models import Jogo, Time
from openpyxl import Workbook
from openpyxl.styles import PatternFill

# --- Funções auxiliares que já validamos ---
def calcular_metricas_btts(time, local):
    if local == 'casa':
        jogos = Jogo.objects.filter(time_casa=time)
        campo_gols_feitos = 'placar_casa_total'
        campo_gols_sofridos = 'placar_fora_total'
    else: # fora
        jogos = Jogo.objects.filter(time_fora=time)
        campo_gols_feitos = 'placar_fora_total'
        campo_gols_sofridos = 'placar_casa_total'
    total_jogos = jogos.count()
    if total_jogos == 0: return None
    jogos_marcando = jogos.filter(**{f'{campo_gols_feitos}__gt': 0}).count()
    jogos_sofrendo = jogos.filter(**{f'{campo_gols_sofridos}__gt': 0}).count()
    return {'pct_marcando': (jogos_marcando / total_jogos) * 100, 'pct_sofrendo': (jogos_sofrendo / total_jogos) * 100}

class Command(BaseCommand):
    help = 'Exporta para Excel todos os jogos com probabilidade ponderada de BTTS >= 75%.'

    def handle(self, *args, **options):
        # --- CONFIGURAÇÕES DO RELATÓRIO ---
        LIGAS_ALVO = ['Brasileirao_Serie_A', 'Brasileirao_serie_B']
        LIMITE_PROBABILIDADE = 75.0
        NOME_ARQUIVO_EXCEL = f'relatorio_btts_seguro_{int(LIMITE_PROBABILIDADE)}pct.xlsx'

        self.stdout.write(self.style.SUCCESS(f"--- Gerando Relatório Excel para BTTS >= {LIMITE_PROBABILIDADE}% ---"))

        # --- ETAPA 1: Buscar todos os jogos históricos ---
        jogos_para_analisar = Jogo.objects.filter(liga__nome__in=LIGAS_ALVO)
        self.stdout.write(f"Analisando {jogos_para_analisar.count()} jogos históricos...")

        jogos_qualificados = []

        # --- ETAPA 2: Calcular a probabilidade para cada jogo e filtrar ---
        for jogo in jogos_para_analisar:
            metricas_casa = calcular_metricas_btts(jogo.time_casa, 'casa')
            metricas_visitante = calcular_metricas_btts(jogo.time_visitante, 'fora')
            if not metricas_casa or not metricas_visitante: continue

            probabilidade_ponderada = (metricas_casa['pct_marcando'] * 0.35) + \
                                      (metricas_visitante['pct_marcando'] * 0.35) + \
                                      (metricas_casa['pct_sofrendo'] * 0.15) + \
                                      (metricas_visitante['pct_sofrendo'] * 0.15)
            probabilidade_ponderada = min(probabilidade_ponderada, 99.0)

            if probabilidade_ponderada >= LIMITE_PROBABILIDADE:
                jogos_qualificados.append((jogo, probabilidade_ponderada))

        total_selecionado = len(jogos_qualificados)
        if total_selecionado == 0:
            self.stdout.write(self.style.WARNING(f"\nNenhum jogo histórico atingiu a probabilidade de {LIMITE_PROBABILIDADE}%."))
            return
        
        # --- ETAPA 3: Criar e preencher o arquivo Excel ---
        self.stdout.write(f"Encontrados {total_selecionado} jogos qualificados. Gerando arquivo '{NOME_ARQUIVO_EXCEL}'...")

        wb = Workbook()
        ws = wb.active
        ws.title = "Jogos BTTS >= 75%"

        headers = ['Data', 'Time da Casa', 'Time de Fora', 'Placar Final', 'Prob. Ponderada (%)', 'Resultado']
        ws.append(headers)

        green_fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
        red_fill = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')

        acertos = 0
        for jogo, probabilidade in jogos_qualificados:
            foi_acerto = jogo.placar_casa_total > 0 and jogo.placar_fora_total > 0
            if foi_acerto:
                acertos += 1
            
            placar = f"{jogo.placar_casa_total}x{jogo.placar_fora_total}"
            resultado_texto = "Acerto" if foi_acerto else "Erro"
            
            row_data = [
                jogo.data.strftime('%d/%m/%Y'),
                jogo.time_casa.nome,
                jogo.time_fora.nome,
                placar,
                f"{probabilidade:.2f}",
                resultado_texto
            ]
            ws.append(row_data)

            fill_style = green_fill if foi_acerto else red_fill
            for cell in ws[ws.max_row]:
                cell.fill = fill_style
        
        wb.save(NOME_ARQUIVO_EXCEL)

        # --- ETAPA 4: Exibir resumo final no terminal ---
        taxa_acerto = (acertos / total_selecionado) * 100 if total_selecionado > 0 else 0
        self.stdout.write("\n" + "="*50)
        self.stdout.write(self.style.SUCCESS("RELATÓRIO GERADO COM SUCESSO"))
        self.stdout.write("="*50)
        self.stdout.write(f"Arquivo: {NOME_ARQUIVO_EXCEL}")
        self.stdout.write(f"Total de jogos no relatório: {total_selecionado}")
        self.stdout.write(f"Taxa de Acerto: {taxa_acerto:.2f}% ({acertos} acertos de {total_selecionado})")
        self.stdout.write("="*50)