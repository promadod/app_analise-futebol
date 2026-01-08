from django.core.management.base import BaseCommand
from app_analise.models import AnalisePreJogo, Destaque

class Command(BaseCommand):
    help = 'Remove espaços em branco do início e do fim dos nomes de mercado.'

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE('Iniciando limpeza dos nomes de mercado...'))

        # Limpa a tabela AnalisePreJogo
        analises = AnalisePreJogo.objects.all()
        count_analises = 0
        for analise in analises:
            mercado_original = analise.mercado
            mercado_limpo = mercado_original.strip() # .strip() remove espaços do início e do fim
            if mercado_original != mercado_limpo:
                analise.mercado = mercado_limpo
                analise.save()
                count_analises += 1
        self.stdout.write(self.style.SUCCESS(f'{count_analises} registros de AnalisePreJogo foram limpos.'))

        # Limpa a tabela Destaque
        destaques = Destaque.objects.all()
        count_destaques = 0
        for destaque in destaques:
            quesito_original = destaque.quesito
            quesito_limpo = quesito_original.strip()
            if quesito_original != quesito_limpo:
                destaque.quesito = quesito_limpo
                destaque.save()
                count_destaques += 1
        self.stdout.write(self.style.SUCCESS(f'{count_destaques} registros de Destaque foram limpos.'))
        
        self.stdout.write(self.style.SUCCESS('Limpeza concluída!'))