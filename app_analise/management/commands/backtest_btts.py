import requests
from bs4 import BeautifulSoup
import re

# Escolha um ID de jogo da Holanda que você sabe que já acabou (ou está rolando)
# Exemplo: Um jogo recente da Eredivisie. Se não souber, pegue da URL da ESPN.
GAME_ID_HOLANDA = "741066" # Exemplo: Ajax vs um time qualquer. TROQUE SE NECESSÁRIO.

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36'
}

def rodar_diagnostico():
    url = f"https://www.espn.com.br/futebol/comentario/_/jogoId/{GAME_ID_HOLANDA}"
    print(f"--- DIAGNÓSTICO PARA JOGO ID: {GAME_ID_HOLANDA} ---")
    print(f"URL: {url}\n")

    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(response.content, 'html.parser')

        # 1. O que o Scraper vê no Título?
        title_tag = soup.find('title').get_text()
        print(f"1. TÍTULO DA PÁGINA (Cru): {title_tag}")
        
        match = re.search(r'^(.+?) \d+-\d+ (.+?) \(', title_tag)
        if match:
            home_title = match.group(1).strip()
            away_title = match.group(2).strip()
            print(f"   -> Nome Casa (Título): '{home_title}'")
            print(f"   -> Nome Fora (Título): '{away_title}'")
        else:
            print("   -> ERRO: Não foi possível extrair nomes do título (talvez pré-jogo?)")

        # 2. O que o Scraper vê no Texto?
        print("\n2. AMOSTRA DO TEXTO (Primeiras 20 linhas com ícone):")
        commentary_wrapper = soup.find('div', class_='MatchCommentary__Table')
        if not commentary_wrapper:
            print("   -> ERRO: Tabela de comentários não encontrada! (A página pode estar vazia)")
            return

        linhas = commentary_wrapper.find_all('tr', class_='Table__TR')
        count = 0
        for linha in linhas:
            if count >= 20: break
            
            details_tag = linha.find('div', class_='MatchCommentary__Comment__GameDetails')
            if details_tag:
                text = details_tag.get_text(strip=True)
                # Imprime o texto para vermos como os times são citados
                print(f"   -> Texto: {text}")
                count += 1

    except Exception as e:
        print(f"Erro: {e}")

if __name__ == "__main__":
    rodar_diagnostico()