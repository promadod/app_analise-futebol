from django.core.management.base import BaseCommand
from django.db.models import Sum, Avg, Count, F
from app_analise.models import Time, Jogo, AnaliseTime

class Command(BaseCommand):
    help = 'Recalcula todas as estatísticas e médias para cada time no modelo AnaliseTime.'

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE('Iniciando o recálculo completo das análises de times...'))

        todos_os_times = Time.objects.all()

        for time in todos_os_times:
            # Pega ou cria o objeto de análise para o time
            analise, created = AnaliseTime.objects.get_or_create(time=time, defaults={'liga': time.liga})

            # Zera as estatísticas antes de recalcular
            analise.jogos_casa = 0
            analise.jogos_fora = 0
            
            # Filtra jogos em casa e fora
            jogos_casa = Jogo.objects.filter(time_casa=time)
            jogos_fora = Jogo.objects.filter(time_fora=time)

            analise.jogos_casa = jogos_casa.count()
            analise.jogos_fora = jogos_fora.count()
            analise.jogos = analise.jogos_casa + analise.jogos_fora

            # Lista de campos para calcular as médias
            campos = [
                'placar', 'finalizacao', 'chutes_no_gol',
                'escanteios', 'cartoes_amarelos'
            ]

            for campo in campos:
                for tempo in ['1t', '2t', 'total']:
                    # Média de stats feitos em casa
                    avg_casa = jogos_casa.aggregate(media=Avg(f'{campo}_casa_{tempo}'))['media'] or 0
                    setattr(analise, f'media_{campo}_casa_{tempo}', avg_casa)

                    # Média de stats feitos fora
                    avg_fora = jogos_fora.aggregate(media=Avg(f'{campo}_fora_{tempo}'))['media'] or 0
                    setattr(analise, f'media_{campo}_fora_{tempo}', avg_fora)
            
            # Calcula as médias gerais (casa + fora)
            if analise.jogos > 0:
                for campo in campos:
                    for tempo in ['1t', '2t', 'total']:
                        total_geral = (getattr(analise, f'media_{campo}_casa_{tempo}') * analise.jogos_casa) + \
                                      (getattr(analise, f'media_{campo}_fora_{tempo}') * analise.jogos_fora)
                        media_geral = total_geral / analise.jogos
                        setattr(analise, f'media_{campo}_geral_{tempo}', media_geral)
            
            analise.save()
            self.stdout.write(self.style.SUCCESS(f'Análises para {time.nome} recalculadas com sucesso.'))
        
        self.stdout.write(self.style.SUCCESS('\nRecálculo de todas as análises concluído.'))