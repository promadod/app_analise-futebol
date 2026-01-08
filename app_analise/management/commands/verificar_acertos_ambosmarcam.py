from django.core.management.base import BaseCommand
from app_analise.models import AnalisePreJogo, Jogo
from datetime import date
from openpyxl import Workbook
from openpyxl.styles import PatternFill

class Command(BaseCommand):
    help = 'Verifica a taxa de acerto para o mercado "Ambos Marcam (Sim) (4F)" e exporta o resultado para Excel.'

    def handle(self, *args, **options):
        # --- CONFIGURAÇÕES DA ANÁLISE ---
        MERCADO_ALVO = 'Ambos Marcam (Sim) (4F)'
        LIMITE_PROBABILIDADE = 85.0
        
        # <-- MUDANÇA PRINCIPAL AQUI
        # Ajustamos os nomes para corresponder exatamente ao que está no seu banco de dados
        LIGAS_ALVO = ['Brasileirao_Serie_A', 'Brasileirao_serie_B']
        
        NOME_ARQUIVO_EXCEL = 'relatorio_ambos_marcam_85pct_br.xlsx'

        self.stdout.write(self.style.SUCCESS(f"--- Iniciando análise para '{MERCADO_ALVO}' ---"))
        self.stdout.write(f"Filtro de Ligas: {', '.join(LIGAS_ALVO)}")

        # --- ETAPA 1: Atualizar resultados ---
        self.stdout.write("Verificando e atualizando resultados de jogos...")
        analises_para_atualizar = AnalisePreJogo.objects.filter(
            mercado=MERCADO_ALVO,
            foi_acerto__isnull=True,
            jogo__data__lt=date.today(),
            jogo__liga__nome__in=LIGAS_ALVO # Adicionado para otimizar
        )
        for analise in analises_para_atualizar:
            jogo = analise.jogo
            ambos_marcaram_de_verdade = jogo.placar_casa_total > 0 and jogo.placar_fora_total > 0
            analise.foi_acerto = ambos_marcaram_de_verdade
            analise.save()

        # --- ETAPA 2: Fazer a consulta principal com filtro de ligas ---
        self.stdout.write(f"Buscando previsões com probabilidade >= {LIMITE_PROBABILIDADE}%...")
        
        previsoes_filtradas = AnalisePreJogo.objects.filter(
            mercado=MERCADO_ALVO,
            probabilidade_calculada__gte=LIMITE_PROBABILIDADE,
            jogo__liga__nome__in=LIGAS_ALVO
        ).select_related('jogo', 'jogo__time_casa', 'jogo__time_fora')

        total_previsoes = previsoes_filtradas.count()

        if total_previsoes == 0:
            self.stdout.write(self.style.WARNING("Nenhuma previsão encontrada para os critérios especificados."))
            return

        acertos = previsoes_filtradas.filter(foi_acerto=True).count()
        erros = total_previsoes - acertos
        percentual_acertos = (acertos / total_previsoes) * 100

        # --- ETAPA 3: Exibir o resumo no terminal ---
        self.stdout.write("\n" + "="*50)
        self.stdout.write(self.style.SUCCESS("RESULTADO DA ANÁLISE (Resumo)"))
        self.stdout.write("="*50)
        self.stdout.write(f"Total de previsões analisadas: {total_previsoes}")
        self.stdout.write(f"Acertos: {acertos} ({percentual_acertos:.2f}%)")
        self.stdout.write(self.style.ERROR(f"Erros:   {erros}"))
        self.stdout.write("="*50)

        # --- ETAPA 4: Criar e preencher o arquivo Excel ---
        self.stdout.write(f"\nGerando relatório em Excel: '{NOME_ARQUIVO_EXCEL}'...")
        
        wb = Workbook()
        ws = wb.active
        ws.title = "Relatório Ambos Marcam"

        headers = ['Data', 'Time da Casa', 'Time de Fora', 'Placar Final', 'Probabilidade Calculada (%)', 'Resultado']
        ws.append(headers)

        green_fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
        red_fill = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')

        for analise in previsoes_filtradas:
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
        
        wb.save(NOME_ARQUIVO_EXCEL)
        
        self.stdout.write(self.style.SUCCESS(f"\nRelatório '{NOME_ARQUIVO_EXCEL}' foi gerado com sucesso!"))