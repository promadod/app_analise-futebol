from django.core.management.base import BaseCommand
from django.db.models import Avg, Sum
from app_analise.models import Jogo, Time

# Reutilizamos as funções auxiliares que já validamos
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
    if total_jogos == 0:
        return None

    jogos_marcando = jogos.filter(**{f'{campo_gols_feitos}__gt': 0}).count()
    jogos_sofrendo = jogos.filter(**{f'{campo_gols_sofridos}__gt': 0}).count()

    return {
        'pct_marcando': (jogos_marcando / total_jogos) * 100,
        'pct_sofrendo': (jogos_sofrendo / total_jogos) * 100,
    }

class Command(BaseCommand):
    help = 'Faz um backtest da probabilidade ponderada de BTTS para as ligas brasileiras.'

    def handle(self, *args, **options):
        # --- CONFIGURAÇÕES DO BACKTEST ---
        LIGAS_ALVO = ['Brasileirao_Serie_A', 'Brasileirao_serie_B']
        LIMITE_PROBABILIDADE = 80.0

        self.stdout.write(self.style.SUCCESS(f"--- Iniciando Backtest do Modelo Ponderado para BTTS ---"))
        self.stdout.write(f"Analisando jogos das ligas: {', '.join(LIGAS_ALVO)}")

        # --- ETAPA 1: Buscar todos os jogos históricos das ligas alvo ---
        jogos_para_analisar = Jogo.objects.filter(liga__nome__in=LIGAS_ALVO)
        total_jogos_historicos = jogos_para_analisar.count()

        if total_jogos_historicos == 0:
            self.stdout.write(self.style.WARNING("Nenhum jogo encontrado nas ligas especificadas."))
            return
            
        self.stdout.write(f"Encontrados {total_jogos_historicos} jogos históricos para analisar...")

        jogos_qualificados = []

        # --- ETAPA 2: Calcular a probabilidade para cada jogo e filtrar ---
        for jogo in jogos_para_analisar:
            time_casa = jogo.time_casa
            time_visitante = jogo.time_fora

            metricas_casa = calcular_metricas_btts(time_casa, 'casa')
            metricas_visitante = calcular_metricas_btts(time_visitante, 'fora')

            if not metricas_casa or not metricas_visitante:
                continue

            # Calcula a probabilidade ponderada para este jogo histórico
            probabilidade_ponderada = (metricas_casa['pct_marcando'] * 0.35) + \
                                      (metricas_visitante['pct_marcando'] * 0.35) + \
                                      (metricas_casa['pct_sofrendo'] * 0.15) + \
                                      (metricas_visitante['pct_sofrendo'] * 0.15)
            
            probabilidade_ponderada = min(probabilidade_ponderada, 99.0)

            # FILTRO: Verifica se o jogo teria sido selecionado pelo nosso critério
            if probabilidade_ponderada >= LIMITE_PROBABILIDADE:
                # Verifica se o resultado real do jogo foi um acerto
                foi_acerto = jogo.placar_casa_total > 0 and jogo.placar_fora_total > 0
                jogos_qualificados.append(foi_acerto)

        # --- ETAPA 3: Calcular e exibir o resultado final ---
        total_selecionado = len(jogos_qualificados)

        if total_selecionado == 0:
            self.stdout.write(self.style.WARNING(f"\nNenhum jogo histórico atingiu a probabilidade calculada de {LIMITE_PROBABILIDADE}%."))
            return

        acertos = sum(1 for resultado in jogos_qualificados if resultado)
        erros = total_selecionado - acertos
        percentual_acertos = (acertos / total_selecionado) * 100 if total_selecionado > 0 else 0

        self.stdout.write("\n" + "="*50)
        self.stdout.write(self.style.SUCCESS("RESULTADO DO BACKTEST"))
        self.stdout.write("="*50)
        self.stdout.write(f"Universo de jogos analisados: {total_jogos_historicos}")
        self.stdout.write(f"Critério: Probabilidade Ponderada >= {LIMITE_PROBABILIDADE}%")
        self.stdout.write("-"*50)
        self.stdout.write(f"Total de jogos que passaram no filtro: {total_selecionado}")
        self.stdout.write(self.style.SUCCESS(f"Acertos: {acertos}"))
        self.stdout.write(self.style.ERROR(f"Erros:   {erros}"))
        self.stdout.write(f"Taxa de Acerto para este filtro: {self.style.SUCCESS(f'{percentual_acertos:.2f}%')}")
        self.stdout.write("="*50)