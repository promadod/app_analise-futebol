from django.urls import path
from . import views

app_name = 'app_analise'

urlpatterns = [
    # -------------------------------------------------------------------------
    #                                 DASHBOARD & CORE
    # -------------------------------------------------------------------------
    path('', views.home, name='home'),
    path('dashboard/banca/<int:banca_id>/', views.home, name='home_banca'),
    path('dashboard/banca/<int:banca_id>/<int:year>/<int:month>/', views.home, name='home_mensal'),

    # -------------------------------------------------------------------------
    #                                 FERRAMENTAS DE ANÁLISE
    # -------------------------------------------------------------------------
    path('analise/', views.painel_de_analise, name='dashboard'),
    path('painel-eficiencia/', views.painel_eficiencia, name='painel_eficiencia'),
    path('tendencias/', views.tendencias_mercado, name='tendencias_mercado'),
    path('explorador/', views.explorador_dados, name='explorador_dados'),
    path('lideres-mercado/', views.lideres_mercado, name='lideres_mercado'),
    path('ranking/', views.ranking_view, name='ranking_view'),
    path('rankings/', views.rankings_view, name='rankings'),
    path('teste-card/<int:time_a_id>/<int:time_b_id>/', views.teste_card_view, name='teste_card'),

    # -------------------------------------------------------------------------
    #                                 GESTÃO (LIGAS, TIMES, JOGOS)
    # -------------------------------------------------------------------------
    path('cadastrar-liga/', views.cadastrar_liga, name='cadastrar_liga'),
    path('cadastrar-time/', views.cadastrar_time, name='cadastrar_time'),
    path('cadastrar-jogo/', views.cadastrar_jogo, name='cadastrar_jogo'),
    
    path('ligas/adicionar/', views.adicionar_liga, name='adicionar_liga'),
    path('gerenciar/', views.gerenciar_ligas, name='gerenciar_ligas'),
    path('ligas/<int:liga_id>/adicionar-time/', views.adicionar_time, name='adicionar_time'),
    path('ligas/<int:liga_id>/jogos/', views.ver_jogos_liga, name='ver_jogos_liga'),
    
    path('jogos/adicionar/', views.adicionar_jogo, name='adicionar_jogo'),

    # -------------------------------------------------------------------------
    #                                 GESTÃO DE APOSTAS & BANCAS
    # -------------------------------------------------------------------------
    path('gestao/dashboard/', views.dashboard_teste_view, name='dashboard_apostas'),
    
    path('gestao/bancas/', views.gerenciar_bancas_view, name='gerenciar_bancas'),
    path('gestao/bancas/nova/', views.criar_banca_view, name='criar_banca'),
    path('gestao/bancas/<int:banca_id>/editar/', views.editar_banca_view, name='editar_banca'),
    path('gestao/bancas/<int:banca_id>/deletar/', views.deletar_banca_view, name='deletar_banca'),
    
    path('gestao/lancamento/', views.lancamento_aposta_view, name='lancamento_aposta'),
    path('gestao/aposta/<int:aposta_id>/editar/', views.editar_aposta_view, name='editar_aposta'),
    path('gestao/aposta/<int:aposta_id>/deletar/', views.deletar_aposta_view, name='deletar_aposta'),
    
    path('gestao/mercados/', views.gerenciar_mercados_view, name='gerenciar_mercados'),
    path('gestao/mercados/<int:mercado_id>/deletar/', views.deletar_mercado_view, name='deletar_mercado'),

    # -------------------------------------------------------------------------
    #                                 SCANNER & AUTOMAÇÃO
    # -------------------------------------------------------------------------
    path('scanner/', views.scanner_buscar_view, name='scanner-buscar'),
    path('scanner/cadastrar-lote/', views.adicionar_jogos_em_lote_view, name='adicionar_jogos_em_lote'),

    # -------------------------------------------------------------------------
    #                                 API ENDPOINTS (JSON)
    # -------------------------------------------------------------------------
    path('api/ligas/', views.listar_ligas_api, name='api_listar_ligas'),
    path('api/rankings/', views.gerar_destaques_da_liga_api, name='api_buscar_rankings'),
    path('api/classificacao/<int:liga_id>/', views.calcular_classificacao_liga, name='api_classificacao_liga'),
    
    path('api/comparar-times/', views.comparar_times_api, name='comparar_times_api'),
    path('api/get-team-stats/<int:time_id>/', views.get_team_stats, name='get_team_stats'),
    path('api/get-custom-stats/<int:time_a_id>/<int:time_b_id>/', views.get_custom_stats_api, name='get_custom_stats_api'),
    
    path('api/get-times/<int:liga_id>/', views.get_times_for_add_jogo, name='api_get_times_legacy'),
    path('api/get-times/<int:liga_id>/', views.get_times_for_liga, name='get_times_for_liga'),
    path('api/get_times_por_liga/', views.get_times_for_liga, name='api_get_times'),
    
    path('api/analisar_probabilidades/', views.analisar_probabilidades, name='api_analisar_probabilidades'),
    path('api/tendencia-analisador/', views.api_tendencia_analisador, name='api_tendencia_analisador'),
    path('api/calcular-btts-ponderado/', views.api_calcular_btts_ponderado, name='api_calcular_btts_ponderado'),
    path('api/calcular-over15-ponderado/', views.api_calcular_over15_ponderado, name='api_calcular_over15_ponderado'),
]