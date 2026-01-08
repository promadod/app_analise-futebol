from django.core.management.base import BaseCommand
from app_analise.models import AnalisePreJogo

class Command(BaseCommand):
    help = 'Diagnostica os filtros para a análise de acertos.'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("--- Iniciando Diagnóstico de Filtros ---"))

        # --- PARTE 1: Listar todos os nomes de liga únicos que têm análises ---
        self.stdout.write("\n[1] Verificando nomes de Liga existentes nas análises:")
        
        ligas_unicas = AnalisePreJogo.objects.values_list('jogo__liga__nome', flat=True).distinct()
        
        if not ligas_unicas:
            self.stdout.write(self.style.WARNING("Nenhuma análise encontrada para nenhuma liga."))
        else:
            self.stdout.write("As seguintes Ligas foram encontradas nas análises:")
            for liga_nome in ligas_unicas:
                self.stdout.write(f"  - '{liga_nome}'")

        # --- PARTE 2: Fazer contagens separadas para cada condição ---
        self.stdout.write("\n[2] Verificando contagem para cada filtro individualmente:")
        
        MERCADO_ALVO = 'Ambos Marcam (Sim) (4F)'
        LIMITE_PROBABILIDADE = 85.0
        LIGAS_ALVO = ['Brasileirao_serie_a', 'Brasileirao_serie_b']

        count_mercado = AnalisePreJogo.objects.filter(mercado=MERCADO_ALVO).count()
        count_prob = AnalisePreJogo.objects.filter(probabilidade_calculada__gte=LIMITE_PROBABILIDADE).count()
        count_ligas = AnalisePreJogo.objects.filter(jogo__liga__nome__in=LIGAS_ALVO).count()
        
        self.stdout.write(f"  - Total de previsões para o mercado '{MERCADO_ALVO}': {count_mercado}")
        self.stdout.write(f"  - Total de previsões com probabilidade >= {LIMITE_PROBABILIDADE}%: {count_prob}")
        self.stdout.write(f"  - Total de previsões nas ligas {LIGAS_ALVO}: {count_ligas}")
        
        # --- PARTE 3: Fazer contagem combinada ---
        self.stdout.write("\n[3] Verificando contagem combinando os filtros:")
        
        count_mercado_e_prob = AnalisePreJogo.objects.filter(
            mercado=MERCADO_ALVO, 
            probabilidade_calculada__gte=LIMITE_PROBABILIDADE
        ).count()
        
        count_mercado_e_ligas = AnalisePreJogo.objects.filter(
            mercado=MERCADO_ALVO, 
            jogo__liga__nome__in=LIGAS_ALVO
        ).count()

        self.stdout.write(f"  - Total para '{MERCADO_ALVO}' E Prob >= {LIMITE_PROBABILIDADE}%: {count_mercado_e_prob}")
        self.stdout.write(f"  - Total para '{MERCADO_ALVO}' E nas Ligas Alvo: {count_mercado_e_ligas}")
        
        self.stdout.write(self.style.SUCCESS("\n--- Diagnóstico Concluído ---"))