"""Superfície do recebimento AME na produção."""
import re

ROTAS = {
    "/", "/api/acesso/me", "/api/acesso/login", "/api/acesso/logout", "/api/contexto",
    "/api/pedidos", "/api/pacientes", "/api/reservas", "/api/unidade", "/api/historico",
    "/api/pedidos/cancelar", "/api/exames/disponiveis", "/api/exames/associar", "/api/desassociar",
    "/api/etiquetas", "/api/etiquetas/confirmar", "/api/configuracoes", "/api/configuracoes/etiqueta",
    "/api/integracoes/salutem/conferir", "/api/integracoes/salutem/pacientes/associar",
    "/api/integracoes/salutem/pacientes/cadastrar", "/api/integracoes/salutem/pedidos",
    "/api/importacoes/agenda", "/api/auditoria",
}
PARAMETRIZADAS = re.compile(
    r"/api/(?:salutem/[12]/(?:pedidos/[0-9]+|importar)|configuracoes/pacientes/[12]"
    r"|rastreio/[RF][0-9]+|importacoes/(?:[12]/executar|execucoes/[0-9]+/itens))"
    r"|/assets/(?:app\.js|estilo\.css|iap\.png|visualizador\.(?:js|css))"
)


def permite(caminho):
    return caminho in ROTAS or PARAMETRIZADAS.fullmatch(caminho) is not None
