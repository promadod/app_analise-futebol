from django.core.management.base import BaseCommand
from django.db.models import Avg, Sum
from app_analise.models import AnalisePreJogo, Jogo, Time
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import PatternFill

# --- Funções auxiliares (as mesmas do script anterior) ---
def calcular_metricas_time(time, local):
    if local == 'casa':
        jogos = Jogo.objects.filter(time_casa=time)
        campo_gols_feitos = 'placar_casa_total'
        campo_gols_sofridos = 'placar_fora_total'
    else:
        jogos = Jogo.objects.filter(time_fora=time)
        campo_gols_feitos = 'placar_fora_total'
        campo_gols_sofridos = 'placar_casa_total'
    total_jogos = jogos.count()
    if total_jogos == 0: return None
    jogos_marcando = jogos.filter(**{f'{campo_gols_feitos}__gt': 0}).count()
    jogos_sofrendo = jogos.filter(**{f'{campo_gols_sofridos}__gt': 0}).count()
    return {'pct_marcando': (jogos_marcando / total_jogos) * 100, 'pct_sofrendo': (jogos_sofrendo / total_jogos) * 100}

def calcular_avg_gp_gc(time):
    jogos_casa = Jogo.objects.filter(time_casa=time)
    jogos_fora = Jogo.objects.filter(time_fora=time)
    total_jogos = jogos_casa.count() + jogos_fora.count()
    if total_jogos == 0: return 0
    gols_pro_casa = jogos_casa.aggregate(soma=Sum('placar_casa_total'))['soma'] or 0
    gols_contra_casa = jogos_casa.aggregate(soma=Sum('placar_fora_total'))['soma'] or 0
    gols_pro_fora = jogos_fora.aggregate(soma=Sum('placar_fora_total'))['soma'] or 0
    gols_contra_fora = jogos_fora.aggregate(soma=Sum('placar_casa_total'))['soma'] or 0
    total_gp_gc = gols_pro_casa + gols_contra_casa + gols_pro_fora + gols_contra_fora
    return total_gp_gc / total_jogos

class Command(BaseCommand):
    help = 'Exporta os jogos de backtest para Excel, separados por pontuação.'

    def escrever_excel(self, lista_analises, nome_arquivo):
        """Função auxiliar para criar um arquivo Excel a partir de uma lista de análises."""
        if not lista_analises:
            self.stdout.write(self.style.WARNING(f"Nenhum jogo para exportar para o arquivo '{nome_arquivo}'."))
            return

        wb = Workbook()
        ws = wb.active
        ws.title = "Jogos Analisados"

        headers = ['Data', 'Time da Casa', 'Time de Fora', 'Placar Final', 'Probabilidade Calculada (%)', 'Resultado']
        ws.append(headers)

        green_fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
        red_fill = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')

        for analise in lista_analises:
            jogo = analise.jogo
            placar = f"{jogo.placar_casa_total}x{jogo.placar_fora_total}"
            resultado_texto = "Acerto" if analise.foi_acerto else "Erro"
            
            row_data = [
                jogo.data.strftime('%d/%m/%Y'),
                jogo.time_casa.nome,
                jogo.time_fora.nome,
                placar,
                f"{analise.probabilidade_calculada:.2f}",
                resultado_texto
            ]
            ws.append(row_data)

            fill_style = green_fill if analise.foi_acerto else red_fill
            for cell in ws[ws.max_row]:
                cell.fill = fill_style
        
        wb.save(nome_arquivo)
        self.stdout.write(self.style.SUCCESS(f"Relatório '{nome_arquivo}' gerado com sucesso com {len(lista_analises)} jogos."))

    def handle(self, *args, **options):
        # --- Configurações da Análise ---
        MERCADO_ALVO = 'Ambos Marcam (Sim) (4F)'
        LIMITE_PROBABILIDADE = 70.0
        LIGAS_ALVO = ['Brasileirao_Serie_A', 'Brasileirao_serie_B']
        SCORES_PARA_EXPORTAR = [3, 4] # <-- Definimos quais pontuações queremos exportar

        self.stdout.write(self.style.SUCCESS(f"--- Exportando Análise de Scores para '{MERCADO_ALVO}' ---"))

        previsoes_originais = AnalisePreJogo.objects.filter(
            mercado=MERCADO_ALVO,
            probabilidade_calculada__gte=LIMITE_PROBABILIDADE,
            jogo__liga__nome__in=LIGAS_ALVO,
            foi_acerto__isnull=False
        ).select_related('jogo', 'jogo__time_casa', 'jogo__time_fora')
        
        self.stdout.write(f"Analisando {previsoes_originais.count()} jogos para separar por pontuação...")

        REGRAS_DE_OURO = {
            'casa_pct_marcando': 86.19,
            'fora_pct_marcando': 74.44,
            'casa_pct_sofrendo': 62.66,
            'fora_pct_sofrendo': 78.59,
            'avg_gp_gc_casa': 2.7,
            'avg_gp_gc_fora': 2.7,
        }
        
        # Dicionário para armazenar a lista de jogos de cada pontuação
        jogos_por_score = defaultdict(list)

        for analise in previsoes_originais:
            jogo = analise.jogo
            metricas_casa = calcular_metricas_time(jogo.time_casa, 'casa')
            metricas_fora = calcular_metricas_time(jogo.time_fora, 'fora')
            avg_gp_gc_casa = calcular_avg_gp_gc(jogo.time_casa)
            avg_gp_gc_fora = calcular_avg_gp_gc(jogo.time_fora)
            if not metricas_casa or not metricas_fora: continue

            score = 0
            if metricas_casa['pct_marcando'] >= REGRAS_DE_OURO['casa_pct_marcando']: score += 1
            if metricas_fora['pct_marcando'] >= REGRAS_DE_OURO['fora_pct_marcando']: score += 1
            if metricas_casa['pct_sofrendo'] >= REGRAS_DE_OURO['casa_pct_sofrendo']: score += 1
            if metricas_fora['pct_sofrendo'] >= REGRAS_DE_OURO['fora_pct_sofrendo']: score += 1
            if avg_gp_gc_casa >= REGRAS_DE_OURO['avg_gp_gc_casa']: score += 1
            if avg_gp_gc_fora >= REGRAS_DE_OURO['avg_gp_gc_fora']: score += 1
            
            # Adiciona o objeto 'analise' completo à lista da sua pontuação
            jogos_por_score[score].append(analise)

        # --- Etapa Final: Exportar os arquivos Excel ---
        self.stdout.write("\n--- Gerando Arquivos Excel ---")
        for score in SCORES_PARA_EXPORTAR:
            nome_arquivo = f"relatorio_score_{score}_de_6.xlsx"
            lista_de_jogos = jogos_por_score.get(score, []) # Pega a lista de jogos para o score atual
            self.escrever_excel(lista_de_jogos, nome_arquivo)