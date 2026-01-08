from django.core.management.base import BaseCommand
from app_analise.models import Jogo, AnalisePreJogo
import re

class Command(BaseCommand):
    help = 'Valida as análises pré-jogo com os resultados reais das partidas concluídas.'

    def handle(self, *args, **options):
        # 1. Encontrar análises pendentes de jogos que já terminaram
        # (Consideramos "terminado" um jogo cujo placar total não é mais zero)
        analises_pendentes = AnalisePreJogo.objects.filter(
            foi_acerto__isnull=True
        ).filter(
            jogo__placar_casa_total__gte=0, # Filtro para garantir que são jogos com dados
            jogo__placar_fora_total__gte=0
        )
        
        jogos_a_validar = Jogo.objects.filter(
            id__in=analises_pendentes.values_list('jogo_id', flat=True).distinct()
        )

        if not jogos_a_validar.exists():
            self.stdout.write(self.style.WARNING('Nenhuma análise pendente encontrada para validar.'))
            return

        self.stdout.write(self.style.SUCCESS(f'Encontrados {jogos_a_validar.count()} jogos com análises pendentes. Iniciando validação...'))

        # 2. Loop através de cada jogo para validar suas análises
        for jogo in jogos_a_validar:
            self.stdout.write(f'\nValidando partida: {jogo}')
            
            # Pega os totais reais do jogo para economizar processamento
            gols_total = jogo.placar_casa_total + jogo.placar_fora_total
            gols_1t = jogo.placar_casa_1t + jogo.placar_fora_1t
            gols_2t = jogo.placar_casa_2t + jogo.placar_fora_2t
            finalizacoes_total = jogo.finalizacao_casa_total + jogo.finalizacao_fora_total
            finalizacoes_1t = jogo.finalizacao_casa_1t + jogo.finalizacao_fora_1t
            finalizacoes_2t = jogo.finalizacao_casa_2t + jogo.finalizacao_fora_2t
            chutes_total = jogo.chutes_no_gol_casa_total + jogo.chutes_no_gol_fora_total
            chutes_1t = jogo.chutes_no_gol_casa_1t + jogo.chutes_no_gol_fora_1t
            chutes_2t = jogo.chutes_no_gol_casa_2t + jogo.chutes_no_gol_fora_2t
            escanteios_total = jogo.escanteios_casa_total + jogo.escanteios_fora_total
            escanteios_1t = jogo.escanteios_casa_1t + jogo.escanteios_fora_1t
            escanteios_2t = jogo.escanteios_casa_2t + jogo.escanteios_fora_2t
            cartoes_total = jogo.cartoes_amarelos_casa_total + jogo.cartoes_amarelos_fora_total
            cartoes_1t = jogo.cartoes_amarelos_casa_1t + jogo.cartoes_amarelos_fora_1t
            cartoes_2t = jogo.cartoes_amarelos_casa_2t + jogo.cartoes_amarelos_fora_2t

            # Loop em cada análise pendente para este jogo
            for analise in jogo.analises_pre_jogo.filter(foi_acerto__isnull=True):
                mercado = analise.mercado
                acertou = False
                resultado_str = ""

                # Usamos regex para extrair o número da linha do mercado (ex: 1.5, 8.5)
                valor_mercado_match = re.search(r'(\d+\.\d+)', mercado)
                valor_mercado = float(valor_mercado_match.group(1)) if valor_mercado_match else 0

                # Lógica de validação para cada mercado
                if 'Gols' in mercado:
                    if '(1T)' in mercado:
                        acertou = gols_1t > valor_mercado
                        resultado_str = f'{gols_1t} Gols (1T)'
                    elif '(2T)' in mercado:
                        acertou = gols_2t > valor_mercado
                        resultado_str = f'{gols_2t} Gols (2T)'
                    else: # Jogo completo
                        acertou = gols_total > valor_mercado
                        resultado_str = f'{gols_total} Gols (Total)'
                
                elif 'Ambos Marcam (Sim)' in mercado:
                    acertou = jogo.placar_casa_total > 0 and jogo.placar_fora_total > 0
                    resultado_str = 'Sim' if acertou else 'Não'

                elif 'Finalizações' in mercado:
                    if '(1T)' in mercado:
                        acertou = finalizacoes_1t > valor_mercado
                        resultado_str = f'{finalizacoes_1t} Finalizações (1T)'
                    elif '(2T)' in mercado:
                        acertou = finalizacoes_2t > valor_mercado
                        resultado_str = f'{finalizacoes_2t} Finalizações (2T)'
                    else:
                        acertou = finalizacoes_total > valor_mercado
                        resultado_str = f'{finalizacoes_total} Finalizações (Total)'

                elif 'Chutes no Gol' in mercado:
                    if '(1T)' in mercado:
                        acertou = chutes_1t > valor_mercado
                        resultado_str = f'{chutes_1t} Chutes (1T)'
                    elif '(2T)' in mercado:
                        acertou = chutes_2t > valor_mercado
                        resultado_str = f'{chutes_2t} Chutes (2T)'
                    else:
                        acertou = chutes_total > valor_mercado
                        resultado_str = f'{chutes_total} Chutes (Total)'

                elif 'Escanteios' in mercado:
                    if '(1T)' in mercado:
                        acertou = escanteios_1t > valor_mercado
                        resultado_str = f'{escanteios_1t} Cantos (1T)'
                    elif '(2T)' in mercado:
                        acertou = escanteios_2t > valor_mercado
                        resultado_str = f'{escanteios_2t} Cantos (2T)'
                    else:
                        acertou = escanteios_total > valor_mercado
                        resultado_str = f'{escanteios_total} Cantos (Total)'
                
                elif 'Cartões' in mercado:
                    if '(1T)' in mercado:
                        acertou = cartoes_1t > valor_mercado
                        resultado_str = f'{cartoes_1t} Cartões (1T)'
                    elif '(2T)' in mercado:
                        acertou = cartoes_2t > valor_mercado
                        resultado_str = f'{cartoes_2t} Cartões (2T)'
                    else:
                        acertou = cartoes_total > valor_mercado
                        resultado_str = f'{cartoes_total} Cartões (Total)'

                # Atualiza o objeto de análise com o resultado
                analise.foi_acerto = acertou
                analise.resultado_real = resultado_str
                analise.save()
                
                status_style = self.style.SUCCESS('Acerto') if acertou else self.style.ERROR('Erro')
                self.stdout.write(f'  - Mercado "{mercado}": {status_style} (Real: {resultado_str})')

        self.stdout.write(self.style.SUCCESS('\nValidação concluída com sucesso!'))