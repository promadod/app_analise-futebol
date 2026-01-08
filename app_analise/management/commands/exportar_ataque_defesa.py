from django.core.management.base import BaseCommand
from django.db.models import Avg
from app_analise.models import Jogo, Time
from openpyxl import Workbook
from openpyxl.styles import PatternFill

class Command(BaseCommand):
    help = 'Exporta para Excel os jogos onde o mandante (ataque > 1) enfrenta o visitante (defesa > 1).'

    def handle(self, *args, **options):
        # --- CONFIGURAÇÕES DO RELATÓRIO ---
        LIGAS_ALVO = ['Brasileirao_Serie_A', 'Brasileirao_serie_B']
        LIMITE_GOLS_MARCADOS_CASA = 1.0
        LIMITE_GOLS_SOFRIDOS_FORA = 1.0
        MINIMO_JOGOS_PARA_ANALISE = 3
        NOME_ARQUIVO_EXCEL = 'relatorio_ataque_vs_defesa.xlsx'

        self.stdout.write(self.style.SUCCESS(f"--- Gerando Relatório: Ataque Forte (Casa) vs Defesa Fraca (Fora) ---"))

        # --- ETAPA 1: Buscar todos os jogos históricos ---
        jogos_para_analisar = Jogo.objects.filter(liga__nome__in=LIGAS_ALVO).order_by('data')
        self.stdout.write(f"Analisando {jogos_para_analisar.count()} jogos históricos...")

        jogos_qualificados = []

        # --- ETAPA 2: Para cada jogo, calcular as médias HISTÓRICAS e aplicar o filtro ---
        for jogo in jogos_para_analisar:
            time_casa = jogo.time_casa
            time_fora = jogo.time_fora
            data_do_jogo = jogo.data

            jogos_anteriores_casa = Jogo.objects.filter(time_casa=time_casa, data__lt=data_do_jogo)
            if jogos_anteriores_casa.count() < MINIMO_JOGOS_PARA_ANALISE:
                continue
                
            media_gols_casa = jogos_anteriores_casa.aggregate(media=Avg('placar_casa_total'))['media'] or 0.0

            jogos_anteriores_fora = Jogo.objects.filter(time_fora=time_fora, data__lt=data_do_jogo)
            if jogos_anteriores_fora.count() < MINIMO_JOGOS_PARA_ANALISE:
                continue
                
            media_gols_sofridos_fora = jogos_anteriores_fora.aggregate(media=Avg('placar_casa_total'))['media'] or 0.0

            if media_gols_casa > LIMITE_GOLS_MARCADOS_CASA and media_gols_sofridos_fora > LIMITE_GOLS_SOFRIDOS_FORA:
                # Guardamos o jogo e as médias que o qualificaram, para incluir no relatório
                jogos_qualificados.append({
                    'jogo': jogo,
                    'media_gols_casa_prejogo': media_gols_casa,
                    'media_gols_sofridos_fora_prejogo': media_gols_sofridos_fora
                })

        # --- ETAPA 3: Criar e preencher o arquivo Excel ---
        total_qualificado = len(jogos_qualificados)

        if total_qualificado == 0:
            self.stdout.write(self.style.WARNING(f"\nNenhum jogo histórico atendeu aos critérios especificados."))
            return
            
        self.stdout.write(f"Encontrados {total_qualificado} jogos qualificados. Gerando arquivo '{NOME_ARQUIVO_EXCEL}'...")

        wb = Workbook()
        ws = wb.active
        ws.title = "Ataque Forte vs Defesa Fraca"

        # Adicionamos as médias pré-jogo ao cabeçalho para facilitar a análise
        headers = [
            'Data', 'Time da Casa', 'Time de Fora', 'Placar Final', 
            'Média Gols Casa (Pré-Jogo)', 'Média Gols Sofridos Fora (Pré-Jogo)', 
            'Resultado (Casa Marcou?)'
        ]
        ws.append(headers)

        green_fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
        red_fill = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')

        acertos = 0
        for item in jogos_qualificados:
            jogo = item['jogo']
            casa_marcou = jogo.placar_casa_total >= 1
            if casa_marcou:
                acertos += 1
            
            placar = f"{jogo.placar_casa_total}x{jogo.placar_fora_total}"
            resultado_texto = "Acerto" if casa_marcou else "Erro"
            
            row_data = [
                jogo.data.strftime('%d/%m/%Y'),
                jogo.time_casa.nome,
                jogo.time_fora.nome,
                placar,
                f"{item['media_gols_casa_prejogo']:.2f}",
                f"{item['media_gols_sofridos_fora_prejogo']:.2f}",
                resultado_texto
            ]
            ws.append(row_data)

            fill_style = green_fill if casa_marcou else red_fill
            for cell in ws[ws.max_row]:
                cell.fill = fill_style
        
        wb.save(NOME_ARQUIVO_EXCEL)

        # --- ETAPA 4: Exibir resumo final no terminal ---
        taxa_acerto = (acertos / total_qualificado) * 100 if total_qualificado > 0 else 0
        self.stdout.write("\n" + "="*50)
        self.stdout.write(self.style.SUCCESS("RELATÓRIO GERADO COM SUCESSO"))
        self.stdout.write("="*50)
        self.stdout.write(f"Arquivo: {NOME_ARQUIVO_EXCEL}")
        self.stdout.write(f"Total de jogos no relatório: {total_qualificado}")
        self.stdout.write(f"Taxa de Acerto: {taxa_acerto:.2f}% ({acertos} acertos de {total_qualificado})")
        self.stdout.write("="*50)