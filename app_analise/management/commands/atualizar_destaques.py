from django.core.management.base import BaseCommand
from app_analise.models import Jogo, Time, Destaque
from django.db.models import Q

class Command(BaseCommand):
    help = 'Analisa os últimos 10 jogos de cada time e salva os destaques de performance.'

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE('Iniciando atualização dos destaques...'))
        
        Destaque.objects.all().delete()
        self.stdout.write(self.style.SUCCESS('Destaques antigos removidos.'))

        todos_os_times = Time.objects.all()
        destaques_encontrados = []

        for time in todos_os_times:
            # CORREÇÃO DO TypeError: Primeiro definimos a consulta...
            ultimos_jogos_queryset = Jogo.objects.filter(
                Q(time_casa=time) | Q(time_fora=time)
            ).order_by('-data')
            
            # ...e depois pegamos a "fatia" e a transformamos em uma lista Python
            ultimos_10_jogos = list(ultimos_jogos_queryset[:10])

            if len(ultimos_10_jogos) < 5:
                continue

            # DICIONÁRIO COMPLETO COM TODOS OS MERCADOS
            mercados_para_testar = {
                # Gols (Total)
                "Mais de 1.5 gols na partida": lambda j: (j.placar_casa_total + j.placar_fora_total) > 1.5,
                "Mais de 2.5 gols na partida": lambda j: (j.placar_casa_total + j.placar_fora_total) > 2.5,
                "Ambos Marcam (Sim)": lambda j: j.placar_casa_total > 0 and j.placar_fora_total > 0,
                
                # Novos mercados de Ambos Marcam por tempo
                "Ambos Marcam (Sim) (1T)": lambda j: j.placar_casa_1t > 0 and j.placar_fora_1t > 0,
                "Ambos Marcam (Sim) (2T)": lambda j: j.placar_casa_2t > 0 and j.placar_fora_2t > 0,
                
                # Gols (Por Tempo)
                "Mais de 0.5 gols (1T)": lambda j: (j.placar_casa_1t + j.placar_fora_1t) > 0.5,
                "Mais de 0.5 gols (2T)": lambda j: (j.placar_casa_2t + j.placar_fora_2t) > 0.5,

                # Finalizações (Por Tempo)
                "Mais de 3.5 finalizações (1T)": lambda j: (j.finalizacao_casa_1t + j.finalizacao_fora_1t) > 3.5,
                "Mais de 3.5 finalizações (2T)": lambda j: (j.finalizacao_casa_2t + j.finalizacao_fora_2t) > 3.5,

                # Chutes no Gol (Por Tempo)
                "Mais de 3.5 chutes no gol (1T)": lambda j: (j.chutes_no_gol_casa_1t + j.chutes_no_gol_fora_1t) > 3.5,
                "Mais de 3.5 chutes no gol (2T)": lambda j: (j.chutes_no_gol_casa_2t + j.chutes_no_gol_fora_2t) > 3.5,
                
                # Escanteios (Total)
                "Mais de 8.5 escanteios na partida": lambda j: (j.escanteios_casa_total + j.escanteios_fora_total) > 8.5,
                "Mais de 9.5 escanteios na partida": lambda j: (j.escanteios_casa_total + j.escanteios_fora_total) > 9.5,
                
                # Escanteios (Por Tempo)
                "Mais de 0.5 escanteios (1T)": lambda j: (j.escanteios_casa_1t + j.escanteios_fora_1t) > 0.5,
                "Mais de 1.5 escanteios (1T)": lambda j: (j.escanteios_casa_1t + j.escanteios_fora_1t) > 1.5,
                "Mais de 2.5 escanteios (1T)": lambda j: (j.escanteios_casa_1t + j.escanteios_fora_1t) > 2.5,
                "Mais de 0.5 escanteios (2T)": lambda j: (j.escanteios_casa_2t + j.escanteios_fora_2t) > 0.5,
                "Mais de 1.5 escanteios (2T)": lambda j: (j.escanteios_casa_2t + j.escanteios_fora_2t) > 1.5,
                "Mais de 2.5 escanteios (2T)": lambda j: (j.escanteios_casa_2t + j.escanteios_fora_2t) > 2.5,

                # Desempenho do Time (Casa/Fora)
                f"{time.nome} marcar gol (Casa)": lambda j: j.time_casa == time and j.placar_casa_total > 0,
                f"{time.nome} marcar gol (Fora)": lambda j: j.time_fora == time and j.placar_fora_total > 0,
                f"{time.nome} sofrer gol (Casa)": lambda j: j.time_casa == time and j.placar_fora_total > 0,
                f"{time.nome} sofrer gol (Fora)": lambda j: j.time_fora == time and j.placar_casa_total > 0,
            }

            for nome_mercado, funcao_validacao in mercados_para_testar.items():
                # CORREÇÃO DO TypeError: Filtramos a lista em Python
                if '(Casa)' in nome_mercado:
                    jogos_relevantes = [j for j in ultimos_10_jogos if j.time_casa == time]
                elif '(Fora)' in nome_mercado:
                    jogos_relevantes = [j for j in ultimos_10_jogos if j.time_fora == time]
                else:
                    jogos_relevantes = ultimos_10_jogos

                if not jogos_relevantes:
                    continue

                acertos = 0
                for jogo in jogos_relevantes:
                    if funcao_validacao(jogo):
                        acertos += 1
                
                percentual = (acertos / len(jogos_relevantes)) * 100
                
                if percentual >= 80:
                    destaque = Destaque(
                        liga=time.liga,
                        time=time,
                        quesito=nome_mercado,
                        acertos=acertos,
                        total_jogos=len(jogos_relevantes),
                        percentual=percentual
                    )
                    destaques_encontrados.append(destaque)
        
        Destaque.objects.bulk_create(destaques_encontrados)
        self.stdout.write(self.style.SUCCESS(f'{len(destaques_encontrados)} novos destaques foram salvos no banco de dados.'))