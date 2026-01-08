from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    """
    Permite acessar um item de um dicionário usando uma variável como chave no template.
    Uso: {{ meu_dicionario|get_item:minha_chave }}
    """
    return dictionary.get(key)