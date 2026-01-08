from django.core.management.base import BaseCommand
from django.utils import timezone
from app_analise.models import Jogo, AnalisePreJogo
from app_analise.utils import calcular_probabilidades_jogo  # <--- Importamos nossa nova função!

class Command(BaseCommand):
    help = 'Calcula e salva as probabilidades pré-jogo para todas as partidas futuras.'

    def handle(self, *args, **options):
        
        self.stdout.write(self.style.NOTICE('Iniciando análise de jogos passados...'))
        
        # 1. Pegar todos os jogos que já aconteceram
        jogos_passados = Jogo.objects.filter(data__lte=timezone.now().date())
        
        if not jogos_passados.exists():
            self.stdout.write(self.style.WARNING('Nenhum jogo passado encontrado no banco de dados para analisar.'))
            return

        self.stdout.write(self.style.SUCCESS(f'Encontrados {jogos_passados.count()} jogos passados. Iniciando análise...'))

        # 2. Loop para processar cada jogo passado
        for jogo in jogos_passados:
            self.stdout.write(f'\nAnalisando partida: {jogo}')

            # 3. Chamar nossa "calculadora" para obter todas as probabilidades
            todas_as_probabilidades = calcular_probabilidades_jogo(jogo)

            if not todas_as_probabilidades:
                self.stdout.write(self.style.ERROR(f'  - Erro: Não foi possível calcular probabilidades. Dados de análise podem estar faltando.'))
                continue

            # 4. Loop para salvar cada probabilidade no banco de dados
            count_created = 0
            count_updated = 0
            for mercado, probabilidade in todas_as_probabilidades.items():
                obj, created = AnalisePreJogo.objects.update_or_create(
                    jogo=jogo,
                    mercado=mercado,
                    defaults={'probabilidade_calculada': probabilidade}
                )
                if created:
                    count_created += 1
                else:
                    count_updated += 1
            
            self.stdout.write(self.style.SUCCESS(f'  - Análise salva: {count_created} criadas, {count_updated} atualizadas.'))

        self.stdout.write(self.style.SUCCESS('\nAnálises pré-jogo para o histórico salvas com sucesso!'))