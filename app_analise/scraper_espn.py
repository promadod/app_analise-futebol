import re
import json
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# -------------------------------------------------------------------------
#                                 CONFIGURAÇÕES
# -------------------------------------------------------------------------

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36'
}

MAPA_DE_NOMES = {
    "PSG": "Paris Saint-Germain",
    "Man City": "Manchester City",
    "Gladbach": "Borussia Mönchengladbach",
    "Hamburg": "Hamburger SV", 
    "Augsburgo": "FC Augsburg",
    "St Pauli": "FC St. Pauli",
    "Cologne": "FC Köln",
    "Mainz ": "FSV Mainz 05",
    "Fortuna": "Fortuna Sittard",
    "PSV": "PSV Eindhoven",
    "Man Utd": "Manchester United",
    "Villareal": "Villarreal",
    "R Sociedad": "Real Sociedad",
    "Atl Madrid": "Atlético de Madrid",
    "Bolonha": "Bologna",
    "Lázio": "Lazio",
    "Leeds": "Leeds United",
    "C Palace": "Crystal Palace",
    "Nottm Forest": "Nottingham Forest",
    "Wolves": "Wolverhampton Wanderers",
}

# -------------------------------------------------------------------------
#                                 PLAYWRIGHT (BUSCA DE IDs)
# -------------------------------------------------------------------------

def buscar_jogos_espn(liga_slug, data_str):
    logs = []
    print(f"--- Iniciando Playwright para buscar IDs ---")
    
    game_ids = []
    data_formatada_url = data_str.replace("-", "")
    URL_AGENDA = f"https://www.espn.com.br/futebol/resultados/_/liga/{liga_slug}/data/{data_formatada_url}"
    
    logs.append(f"Buscando jogos com Playwright em: {URL_AGENDA}")

    browser = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--disable-gpu"])
            context = browser.new_context(
                user_agent=HEADERS['User-Agent'],
                java_script_enabled=True,
                ignore_https_errors=True,
                viewport={'width': 1280, 'height': 800}
            )
            page = context.new_page()
            page.goto(URL_AGENDA, timeout=60000, wait_until='domcontentloaded')

            try:
                cookie_button_selector = "#onetrust-accept-btn-handler"
                page.wait_for_selector(cookie_button_selector, timeout=5000)
                page.click(cookie_button_selector)
                logs.append("(Debug: Banner de cookie aceito.)")
            except Exception as e:
                logs.append("(Debug: Banner de cookie não encontrado ou erro ao aceitar.)")

            scoreboard_selector = "section.Scoreboard"
            page.wait_for_selector(scoreboard_selector, timeout=15000, state='visible')
            logs.append(f"(Debug: Conteúdo '{scoreboard_selector}' carregado.)")

            links_de_jogos = page.query_selector_all("a[href*='/futebol/partida/_/jogoId/']")
            
            ids_encontrados = set()
            for link in links_de_jogos:
                href = link.get_attribute('href')
                match = re.search(r'/jogoId/(\d+)', href)
                if match:
                    ids_encontrados.add(match.group(1))
            
            game_ids = list(ids_encontrados)
            logs.append(f"Encontrados {len(game_ids)} jogos.")

            browser.close()
            
    except Exception as e:
        error_message = f"ERRO GERAL no Playwright: {e}"
        print(error_message)
        logs.append(error_message)
        if 'timeout' in str(e).lower():
            logs.append(f"Call Log: {e}")
        if browser:
            browser.close()
        return None, logs

    return game_ids, logs

# -------------------------------------------------------------------------
#                                 HELPERS DE TEXTO
# -------------------------------------------------------------------------

def get_periodo(timestamp_str):
    try:
        minuto_limpo = timestamp_str.replace("'", "")
        minuto_str = minuto_limpo.split('+')[0]
        minuto = int(minuto_str)
        return "1T" if minuto <= 45 else "2T"
    except ValueError:
        return None

def extrair_nomes_do_titulo(soup):
    try:
        title_tag = soup.find('title').get_text()
        match = re.search(r'^(.+?) \d+-\d+ (.+?) \(', title_tag)
        if match:
            home_team_name = match.group(1).strip() 
            away_team_name = match.group(2).strip() 
            return home_team_name, away_team_name
    except Exception as e:
        print(f"[ERRO] extrair_nomes_do_titulo: {e}")
    return None, None

def find_team_in_text(text, home_name, away_name):
    team_name_found = None
    
    match_paren = re.search(r'\((.*?)\)', text)
    match_corner = re.search(r'Escanteio, (.*?)\.', text)

    if match_paren:
        team_name_found = match_paren.group(1) 
    elif match_corner:
        team_name_found = match_corner.group(1)

    if not team_name_found:
        return None
        
    home_name_corrigido = MAPA_DE_NOMES.get(home_name, home_name) 
    away_name_corrigido = MAPA_DE_NOMES.get(away_name, away_name) 

    try:
        if (home_name_corrigido in team_name_found or team_name_found in home_name_corrigido):
            return 'Casa'
        elif (away_name_corrigido in team_name_found or team_name_found in away_name_corrigido):
            return 'Fora'
    except Exception:
        pass 
        
    return None

# -------------------------------------------------------------------------
#                                 RASPAGEM DE ESTATÍSTICAS
# -------------------------------------------------------------------------

def raspar_estatisticas_jogo(game_id):
    URL_COMENTARIOS = f"https://www.espn.com.br/futebol/comentario/_/jogoId/{game_id}"
    print(f"--- Iniciando raspagem V13 para Jogo ID: {game_id} ---")
    print(f"URL: {URL_COMENTARIOS}")
    
    stats_1T = {
        'placar_casa_1t': 0, 'placar_fora_1t': 0,
        'finalizacao_casa_1t': 0, 'finalizacao_fora_1t': 0,
        'chutes_no_gol_casa_1t': 0, 'chutes_no_gol_fora_1t': 0,
        'escanteios_casa_1t': 0, 'escanteios_fora_1t': 0,
        'cartoes_amarelos_casa_1t': 0, 'cartoes_amarelos_fora_1t': 0
    }
    stats_2T = {
        'placar_casa_2t': 0, 'placar_fora_2t': 0,
        'finalizacao_casa_2t': 0, 'finalizacao_fora_2t': 0,
        'chutes_no_gol_casa_2t': 0, 'chutes_no_gol_fora_2t': 0,
        'escanteios_casa_2t': 0, 'escanteios_fora_2t': 0,
        'cartoes_amarelos_casa_2t': 0, 'cartoes_amarelos_fora_2t': 0
    }
    
    placar_1T_contingencia = {'Casa': None, 'Fora': None}
    placar_Final_contingencia = {'Casa': None, 'Fora': None}
    
    home_name = "Erro"
    away_name = "Erro"

    try:
        response = requests.get(URL_COMENTARIOS, headers=HEADERS, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, 'html.parser')
        
        home_name, away_name = extrair_nomes_do_titulo(soup)
        if not home_name:
             raise ValueError(f"Não foi possível extrair nomes do <title> (Provavelmente pré-jogo)")
        
        print(f"Jogo Identificado: {home_name} (Casa) vs {away_name} (Fora)\n")
        print("--- Log de Eventos Encontrados (Baseado em Texto) ---")

        commentary_wrapper = soup.find('div', class_='MatchCommentary__Table')
        if not commentary_wrapper:
            raise ValueError(f"Tabela 'MatchCommentary__Table' não encontrada.")

        linhas = commentary_wrapper.find_all('tr', class_='Table__TR')
        
        for linha in linhas:
            timestamp_tag = linha.find(class_='MatchCommentary__Comment__Timestamp')
            details_tag = linha.find(class_='MatchCommentary__Comment__GameDetails')

            if not all([timestamp_tag, details_tag]):
                continue

            timestamp_str = timestamp_tag.get_text(strip=True)
            details_text = details_tag.get_text(strip=True)
            
            periodo = get_periodo(timestamp_str)
            
            if "Fim do primeiro tempo," in details_text:
                match = re.search(r', (.+?) (\d+), (.+?) (\d+)\.', details_text)
                if match:
                    nome_time1 = match.group(1).strip()
                    placar_time1 = int(match.group(2))
                    nome_time2 = match.group(3).strip()
                    placar_time2 = int(match.group(4))
                    
                    nome1_corrigido = MAPA_DE_NOMES.get(nome_time1, nome_time1)
                    if (home_name in nome1_corrigido or nome1_corrigido in home_name):
                        placar_1T_contingencia['Casa'] = placar_time1
                        placar_1T_contingencia['Fora'] = placar_time2
                    else:
                        placar_1T_contingencia['Casa'] = placar_time2
                        placar_1T_contingencia['Fora'] = placar_time1
                        
                    print(f"  [CONTINGÊNCIA 1T] Placar 1T: Casa {placar_1T_contingencia['Casa']} x Fora {placar_1T_contingencia['Fora']}")

            if "Fim do Jogo," in details_text:
                match = re.search(r', (.+?) (\d+), (.+?) (\d+)\.', details_text)
                if match:
                    nome_time1 = match.group(1).strip()
                    placar_time1 = int(match.group(2))
                    nome_time2 = match.group(3).strip()
                    placar_time2 = int(match.group(4))

                    nome1_corrigido = MAPA_DE_NOMES.get(nome_time1, nome_time1)
                    if (home_name in nome1_corrigido or nome1_corrigido in home_name):
                        placar_Final_contingencia['Casa'] = placar_time1
                        placar_Final_contingencia['Fora'] = placar_time2
                    else:
                        placar_Final_contingencia['Casa'] = placar_time2
                        placar_Final_contingencia['Fora'] = placar_time1
                        
                    print(f"  [CONTINGÊNCIA FINAL] Placar Fim de Jogo: Casa {placar_Final_contingencia['Casa']} x Fora {placar_Final_contingencia['Fora']}")
           
            if not periodo:
                continue

            stats_dict = stats_1T if periodo == "1T" else stats_2T
            team_found = None
            team_key_suffix = None
            evento_encontrado = None

            if details_text.startswith("Gol!"):
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'placar_{team_key_suffix}_{periodo.lower()}'] += 1
                    stats_dict[f'chutes_no_gol_{team_key_suffix}_{periodo.lower()}'] += 1
                    stats_dict[f'finalizacao_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"GOL para {team_found}!"
            
            elif details_text.startswith("Gol contra marcado por"):
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_oposto_key_suffix = 'fora' if team_found == 'Casa' else 'casa'
                    team_oposto_nome = 'Fora' if team_found == 'Casa' else 'Casa'
                    stats_dict[f'placar_{team_oposto_key_suffix}_{periodo.lower()}'] += 1
                    stats_dict[f'chutes_no_gol_{team_oposto_key_suffix}_{periodo.lower()}'] += 1
                    stats_dict[f'finalizacao_{team_oposto_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"GOL CONTRA! (Ponto para {team_oposto_nome})"

            elif "recebe cartão amarelo" in details_text:
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'cartoes_amarelos_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"Cartão Amarelo para {team_found}."

            elif details_text.startswith("Escanteio,"):
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'escanteios_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"Escanteio para {team_found}."
            
            elif details_text.startswith("Finalização defendida"):
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'chutes_no_gol_{team_key_suffix}_{periodo.lower()}'] += 1
                    stats_dict[f'finalizacao_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"Chute no Gol (Defendido) para {team_found}."

            elif details_text.startswith("Finalização bloqueada"):
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'finalizacao_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"Chute Bloqueado para {team_found}."
            
            elif details_text.startswith("Oportunidade perdida"):
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'finalizacao_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"Chute Para Fora (Oportunidade Perdida) para {team_found}."
            
            elif "bate no poste" in details_text or "bate na trave" in details_text:
                team_found = find_team_in_text(details_text, home_name, away_name)
                if team_found:
                    team_key_suffix = 'casa' if team_found == 'Casa' else 'fora'
                    stats_dict[f'finalizacao_{team_key_suffix}_{periodo.lower()}'] += 1
                    evento_encontrado = f"Chute na Trave/Poste para {team_found}."
            
            if evento_encontrado:
                 print(f"  [OK] {timestamp_str} ({periodo}): {evento_encontrado} | {details_text[:60]}...")

    except Exception as e:
        print(f"ERRO CRÍTICO no script de raspagem: {e}")
        return None, f"FALHA (ID: {game_id}): {e}"

    print("\n--- APLICANDO CONTINGÊNCIA DE PLACAR (V11) ---")

    if placar_1T_contingencia['Casa'] is not None:
        gols_raspados_casa_1t = stats_1T['placar_casa_1t']
        gols_reais_casa_1t = placar_1T_contingencia['Casa']
        gols_faltantes_casa_1t = gols_reais_casa_1t - gols_raspados_casa_1t
        
        if gols_faltantes_casa_1t > 0:
            print(f"  [ALERTA 1T Casa] Corrigindo {gols_faltantes_casa_1t} Gols, Finalizações e Chutes no Gol perdidos.")
            stats_1T['placar_casa_1t'] = gols_reais_casa_1t
            stats_1T['finalizacao_casa_1t'] += gols_faltantes_casa_1t
            stats_1T['chutes_no_gol_casa_1t'] += gols_faltantes_casa_1t
        
        gols_raspados_fora_1t = stats_1T['placar_fora_1t']
        gols_reais_fora_1t = placar_1T_contingencia['Fora']
        gols_faltantes_fora_1t = gols_reais_fora_1t - gols_raspados_fora_1t
        
        if gols_faltantes_fora_1t > 0:
            print(f"  [ALERTA 1T Fora] Corrigindo {gols_faltantes_fora_1t} Gols, Finalizações e Chutes no Gol perdidos.")
            stats_1T['placar_fora_1t'] = gols_reais_fora_1t
            stats_1T['finalizacao_fora_1t'] += gols_faltantes_fora_1t
            stats_1T['chutes_no_gol_fora_1t'] += gols_faltantes_fora_1t
    else:
         print("  [INFO] Sem dados de contingência do 1T. Usando valores raspados.")

    if placar_Final_contingencia['Casa'] is not None:
        gols_casa_final = placar_Final_contingencia['Casa']
        gols_casa_2t_esperado = gols_casa_final - stats_1T['placar_casa_1t'] 
        gols_raspados_casa_2t = stats_2T['placar_casa_2t']
        gols_faltantes_casa_2t = gols_casa_2t_esperado - gols_raspados_casa_2t
        
        if gols_faltantes_casa_2t > 0:
            print(f"  [ALERTA 2T Casa] Corrigindo {gols_faltantes_casa_2t} Gols, Finalizações e Chutes no Gol perdidos.")
            stats_2T['placar_casa_2t'] = gols_casa_2t_esperado
            stats_2T['finalizacao_casa_2t'] += gols_faltantes_casa_2t
            stats_2T['chutes_no_gol_casa_2t'] += gols_faltantes_casa_2t

        gols_fora_final = placar_Final_contingencia['Fora']
        gols_fora_2t_esperado = gols_fora_final - stats_1T['placar_fora_1t'] 
        gols_raspados_fora_2t = stats_2T['placar_fora_2t']
        gols_faltantes_fora_2t = gols_fora_2t_esperado - gols_raspados_fora_2t

        if gols_faltantes_fora_2t > 0:
            print(f"  [ALERTA 2T Fora] Corrigindo {gols_faltantes_fora_2t} Gols, Finalizações e Chutes no Gol perdidos.")
            stats_2T['placar_fora_2t'] = gols_fora_2t_esperado
            stats_2T['finalizacao_fora_2t'] += gols_faltantes_fora_2t
            stats_2T['chutes_no_gol_fora_2t'] += gols_faltantes_fora_2t
    else:
        print("  [INFO] Sem dados de contingência do 2T (Fim de Jogo). Usando valores raspados.")

    print("\n--- RELATÓRIO FINAL (PRONTO PARA A VIEW) ---")
    
    dados_jogo = {
        'game_id': game_id,
        'nome_casa': home_name,
        'nome_fora': away_name,
        'stats_1t': stats_1T,
        'stats_2t': stats_2T,
    }
    
    print(f"1T: {json.dumps(stats_1T)}")
    print(f"2T: {json.dumps(stats_2T)}")
    
    return dados_jogo, None