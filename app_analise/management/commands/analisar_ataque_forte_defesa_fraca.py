from django.core.management.base import BaseCommand
from django.db.models import Avg
from app_analise.models import Jogo, Time

class Command(BaseCommand):
    help = 'Analisa a frequência de gols do mandante em jogos onde Ataque (Casa) > 1 e Defesa (Fora) > 1.'

    def handle(self, *args, **options):
        # --- CONFIGURAÇÕES DO BACKTEST ---
        LIGAS_ALVO = ['Brasileirao_Serie_A', 'Brasileirao_serie_B']
        LIMITE_GOLS_MARCADOS_CASA = 1.0
        LIMITE_GOLS_SOFRIDOS_FORA = 1.0
        MINIMO_JOGOS_PARA_ANALISE = 3

        self.stdout.write(self.style.SUCCESS(f"--- Iniciando Backtest: Mandante Marca Gol (Ataque Forte vs Defesa Fraca) ---"))
        self.stdout.write(f"Analisando jogos das ligas: {', '.join(LIGAS_ALVO)}")

        # --- ETAPA 1: Buscar todos os jogos históricos ---
        jogos_para_analisar = Jogo.objects.filter(liga__nome__in=LIGAS_ALVO).order_by('data')
        total_jogos_historicos = jogos_para_analisar.count()
        self.stdout.write(f"Encontrados {total_jogos_historicos} jogos históricos para analisar...")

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
                jogos_qualificados.append(jogo)

        # --- ETAPA 3: Calcular os resultados para os jogos qualificados ---
        total_qualificado = len(jogos_qualificados)

        if total_qualificado == 0:
            self.stdout.write(self.style.WARNING(f"\nNenhum jogo histórico atendeu aos critérios especificados."))
            return

        # <-- MUDANÇA PRINCIPAL AQUI -->
        # Agora contamos apenas se o time da casa marcou 1 ou mais gols.
        acertos_mandante_marca = 0
        for jogo in jogos_qualificados:
            if jogo.placar_casa_total >= 1:
                acertos_mandante_marca += 1
        
        percentual_acertos = (acertos_mandante_marca / total_qualificado) * 100

        # --- ETAPA 4: Exibir o resultado final ---
        self.stdout.write("\n" + "="*60)
        self.stdout.write(self.style.SUCCESS("RESULTADO DO BACKTEST"))
        self.stdout.write("="*60)
        self.stdout.write(f"Critérios:")
        self.stdout.write(f"  - Média Gols Marcados (Casa) > {LIMITE_GOLS_MARCADOS_CASA}")
        self.stdout.write(f"  - Média Gols Sofridos (Fora) > {LIMITE_GOLS_SOFRIDOS_FORA}")
        self.stdout.write("-"*60)
        self.stdout.write(f"Total de jogos históricos analisados: {total_jogos_historicos}")
        self.stdout.write(f"Total de jogos que passaram no filtro: {total_qualificado}")
        self.stdout.write("="*60)

        # <-- MUDANÇA PRINCIPAL AQUI -->
        self.stdout.write(self.style.NOTICE(f"\nResultado para 'Mandante Marca 1 ou mais gols':"))
        self.stdout.write(f"  - Acertos: {acertos_mandante_marca} de {total_qualificado}")
        self.stdout.write(f"  - Taxa de Acerto: {self.style.SUCCESS(f'{percentual_acertos:.2f}%')}")
        self.stdout.write("="*60)