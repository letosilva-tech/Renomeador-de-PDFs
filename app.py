
import streamlit as st
import pandas as pd
import io
import re
import unicodedata

from decimal import Decimal, InvalidOperation


# ============================================================
# CONFIGURAÇÕES
# ============================================================

st.set_page_config(
    page_title="Cruzamento Extrato x Anexo 4",
    page_icon="📊",
    layout="wide"
)

LIMITE_ESTADOS = 200000


# ============================================================
# FUNÇÕES DE NORMALIZAÇÃO
# ============================================================

def normalizar_cabecalho(valor):
    texto = unicodedata.normalize("NFKD", str(valor))
    texto = "".join(
        c for c in texto
        if not unicodedata.combining(c)
    )

    texto = texto.lower().strip()

    return re.sub(r"[^a-z0-9]", "", texto)


def localizar_coluna(df, nome):
    procurado = normalizar_cabecalho(nome)

    for coluna in df.columns:
        if normalizar_cabecalho(coluna) == procurado:
            return coluna

    return None


def normalizar_op(valor):
    if pd.isna(valor):
        return ""

    texto = str(valor).strip()

    if texto.endswith(".0"):
        texto = texto[:-2]

    return texto


def formatar_op(valor):
    if pd.isna(valor):
        return ""

    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))

    return str(valor).strip()


# ============================================================
# CONVERTER VALORES PARA CENTAVOS
# ============================================================

def converter_centavos(valor):

    if pd.isna(valor):
        return None

    if isinstance(valor, (int, float)):
        try:
            return int(
                (Decimal(str(valor)) * 100).quantize(
                    Decimal("1")
                )
            )
        except Exception:
            return None

    texto = str(valor).strip()

    texto = texto.replace("R$", "")
    texto = texto.replace("\xa0", "")
    texto = texto.replace(" ", "")

    if texto == "":
        return None

    # Formato brasileiro:
    # 1.500,00 -> 1500.00

    if "," in texto:
        texto = texto.replace(".", "")
        texto = texto.replace(",", ".")

    try:
        numero = Decimal(texto)

        return int(
            (numero * 100).quantize(
                Decimal("1")
            )
        )

    except (InvalidOperation, ValueError):
        return None


def formatar_moeda(centavos):

    if centavos is None:
        return ""

    valor = centavos / 100

    return (
        f"{valor:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


# ============================================================
# PREPARAR COLUNAS M E N DO EXTRATO
# ============================================================

def preparar_colunas_extrato(df):

    df = df.copy()

    coluna_op = localizar_coluna(
        df,
        "Ordem de Pagamento"
    )

    coluna_item = localizar_coluna(
        df,
        "Item"
    )

    # Se as colunas já existirem, reutiliza.
    # Caso contrário, insere nas posições M e N.

    if coluna_op is None:

        while len(df.columns) < 12:
            df[f"Coluna_{len(df.columns) + 1}"] = ""

        df.insert(
            12,
            "Ordem de Pagamento",
            ""
        )

    else:

        df = df.rename(
            columns={
                coluna_op: "Ordem de Pagamento"
            }
        )

    if coluna_item is None:

        posicao = list(df.columns).index(
            "Ordem de Pagamento"
        ) + 1

        df.insert(
            posicao,
            "Item",
            ""
        )

    else:

        df = df.rename(
            columns={
                coluna_item: "Item"
            }
        )

    return df


# ============================================================
# ALGORITMO DE COMBINAÇÃO DE OPs
# ============================================================

def encontrar_combinacoes(
    valor_alvo,
    itens_disponiveis,
    limite_estados=LIMITE_ESTADOS
):

    """
    Procura combinações de valores do Anexo 4
    cuja soma corresponda exatamente ao valor
    da saída bancária.

    Retorna no máximo duas combinações:
    - Uma combinação encontrada: pode ser única.
    - Duas combinações: existe ambiguidade.

    Se atingir o limite de estados, sinaliza
    que a busca pode estar incompleta.
    """

    dp = {
        0: [()]
    }

    truncado = False

    for indice, item in enumerate(itens_disponiveis):

        valor = item["valor_centavos"]

        if valor is None or valor <= 0:
            continue

        if valor > valor_alvo:
            continue

        novos = {}

        for soma_atual, combinacoes in list(dp.items()):

            nova_soma = soma_atual + valor

            if nova_soma > valor_alvo:
                continue

            for combinacao in combinacoes:

                nova_combinacao = (
                    combinacao + (indice,)
                )

                if nova_soma not in novos:
                    novos[nova_soma] = []

                if len(novos[nova_soma]) < 2:
                    novos[nova_soma].append(
                        nova_combinacao
                    )

        for soma, combinacoes in novos.items():

            if soma not in dp:
                dp[soma] = []

            for combinacao in combinacoes:

                if len(dp[soma]) < 2:
                    dp[soma].append(combinacao)

        if len(dp) >= limite_estados:
            truncado = True
            break

    combinacoes = dp.get(
        valor_alvo,
        []
    )

    return combinacoes, truncado


# ============================================================
# CRUZAMENTO DO EXTRATO COM ANEXO 4
# ============================================================

def cruzar_planilhas(df_extrato, df_anexo):

    df_extrato = preparar_colunas_extrato(
        df_extrato
    )

    # Identificar colunas do extrato

    coluna_valor = localizar_coluna(
        df_extrato,
        "Valor R$"
    )

    coluna_inf = localizar_coluna(
        df_extrato,
        "Inf."
    )

    coluna_data = localizar_coluna(
        df_extrato,
        "Data balancete"
    )

    if coluna_valor is None:
        raise ValueError(
            "Não encontrei a coluna Valor R$ no extrato."
        )

    if coluna_inf is None:
        raise ValueError(
            "Não encontrei a coluna Inf. no extrato."
        )

    # Identificar colunas do Anexo 4

    coluna_op = localizar_coluna(
        df_anexo,
        "DOCUMENTO-OP"
    )

    coluna_pagamento = localizar_coluna(
        df_anexo,
        "PAGAMENTO-VALOR"
    )

    if coluna_op is None:
        raise ValueError(
            "Não encontrei DOCUMENTO-OP no Anexo 4."
        )

    if coluna_pagamento is None:
        raise ValueError(
            "Não encontrei PAGAMENTO-VALOR no Anexo 4."
        )

    # --------------------------------------------------------
    # PREPARAR ITENS DO ANEXO 4
    # --------------------------------------------------------

    itens_anexo = []

    for indice, linha in df_anexo.iterrows():

        op = formatar_op(
            linha[coluna_op]
        )

        valor = converter_centavos(
            linha[coluna_pagamento]
        )

        if op == "" or valor is None or valor <= 0:
            continue

        itens_anexo.append({
            "indice": indice,
            "op": op,
            "valor_centavos": valor,
            "utilizado": False
        })

    # --------------------------------------------------------
    # PROCESSAR EXTRATO
    # --------------------------------------------------------

    linhas_saida = []
    relatorio = []

    quantidade_linhas = len(df_extrato)

    for numero_item, (indice, linha) in enumerate(
        df_extrato.iterrows(),
        start=1
    ):

        informacao = str(
            linha[coluna_inf]
        ).strip().upper()

        valor_extrato = converter_centavos(
            linha[coluna_valor]
        )

        # Cada linha original recebe um Item.
        # Todas as cópias manterão esse mesmo número.

        item_original = numero_item

        linha_base = linha.copy()

        # ----------------------------------------------------
        # SOMENTE SAÍDAS "D" SERÃO CRUZADAS
        # ----------------------------------------------------

        if informacao != "D":

            linha_base["Ordem de Pagamento"] = ""
            linha_base["Item"] = item_original

            linhas_saida.append(
                linha_base
            )

            continue

        # ----------------------------------------------------
        # VALOR INVÁLIDO
        # ----------------------------------------------------

        if valor_extrato is None or valor_extrato <= 0:

            linha_base["Ordem de Pagamento"] = ""
            linha_base["Item"] = item_original

            linhas_saida.append(
                linha_base
            )

            relatorio.append({
                "Linha original": numero_item,
                "Data balancete": (
                    linha[coluna_data]
                    if coluna_data else ""
                ),
                "Valor do extrato": "",
                "Item": item_original,
                "OPs encontradas": "",
                "Quantidade de OPs": 0,
                "Status": "Valor inválido"
            })

            continue

        # ----------------------------------------------------
        # ITENS AINDA NÃO UTILIZADOS
        # ----------------------------------------------------

        disponiveis = [
            item
            for item in itens_anexo
            if not item["utilizado"]
        ]

        # ----------------------------------------------------
        # PRIMEIRO: PROCURAR UMA OP INDIVIDUAL
        # ----------------------------------------------------

        correspondencias_diretas = [
            indice_item
            for indice_item, item in enumerate(disponiveis)
            if item["valor_centavos"] == valor_extrato
        ]

        combinacao_encontrada = None
        status = ""

        if len(correspondencias_diretas) == 1:

            combinacao_encontrada = (
                correspondencias_diretas[0],
            )

            status = "Correspondência individual"

        elif len(correspondencias_diretas) > 1:

            status = (
                "Ambíguo: mais de uma OP com o mesmo valor"
            )

        else:

            # ------------------------------------------------
            # SEGUNDO: PROCURAR SOMA DE VÁRIAS OPs
            # ------------------------------------------------

            combinacoes, truncado = encontrar_combinacoes(
                valor_extrato,
                disponiveis
            )

            if len(combinacoes) == 1 and not truncado:

                combinacao_encontrada = combinacoes[0]

                status = (
                    "Correspondência por aglutinação"
                )

            elif len(combinacoes) > 1:

                status = (
                    "Ambíguo: mais de uma combinação possível"
                )

            elif truncado:

                status = (
                    "Busca incompleta: limite de processamento atingido"
                )

            else:

                status = "Não encontrada"

        # ----------------------------------------------------
        # GERAR LINHAS DO EXTRATO
        # ----------------------------------------------------

        ops_encontradas = []

        if combinacao_encontrada is not None:

            for indice_item in combinacao_encontrada:

                item_anexo = disponiveis[
                    indice_item
                ]

                op_encontrada = item_anexo["op"]

                ops_encontradas.append(
                    op_encontrada
                )

                # Marcar OP como utilizada.
                # Ela não poderá ser usada novamente.

                item_anexo["utilizado"] = True

                # Criar uma cópia da linha original

                nova_linha = linha.copy()

                nova_linha["Ordem de Pagamento"] = (
                    op_encontrada
                )

                # Todas as OPs da mesma saída
                # recebem o mesmo Item.

                nova_linha["Item"] = item_original

                linhas_saida.append(
                    nova_linha
                )

        else:

            # Quando não encontrar correspondência,
            # manter a linha original sem OP.

            linha_base["Ordem de Pagamento"] = ""
            linha_base["Item"] = item_original

            linhas_saida.append(
                linha_base
            )

        # ----------------------------------------------------
        # RELATÓRIO DE CONCILIAÇÃO
        # ----------------------------------------------------

        relatorio.append({

            "Linha original": numero_item,

            "Data balancete": (
                linha[coluna_data]
                if coluna_data else ""
            ),

            "Valor do extrato": formatar_moeda(
                valor_extrato
            ),

            "Item": item_original,

            "OPs encontradas": ", ".join(
                ops_encontradas
            ),

            "Quantidade de OPs": len(
                ops_encontradas
            ),

            "Status": status

        })

    # --------------------------------------------------------
    # GERAR DATAFRAME FINAL
    # --------------------------------------------------------

    df_final = pd.DataFrame(
        linhas_saida
    )

    df_final.reset_index(
        drop=True,
        inplace=True
    )

    # Garantir posição das colunas M e N

    colunas = list(df_final.columns)

    colunas.remove("Ordem de Pagamento")
    colunas.remove("Item")

    colunas.insert(
        12,
        "Ordem de Pagamento"
    )

    colunas.insert(
        13,
        "Item"
    )

    df_final = df_final[colunas]

    df_relatorio = pd.DataFrame(
        relatorio
    )

    return (
        df_final,
        df_relatorio
    )


# ============================================================
# INTERFACE STREAMLIT
# ============================================================

st.title(
    "📊 Cruzamento Extrato Bancário x Anexo 4"
)

st.write(
    """
    O sistema compara as saídas do extrato bancário
    com os pagamentos do Anexo 4, identifica as
    Ordens de Pagamento e desmembra as linhas
    quando uma saída corresponde à soma de vários títulos.
    """
)

st.info(
    """
    **Regra do Item:** a numeração começa em 1 e segue
    a ordem original do extrato. Quando uma saída gera
    várias linhas, todas recebem o mesmo Item.
    """
)

st.divider()

# ------------------------------------------------------------
# UPLOAD EXTRATO
# ------------------------------------------------------------

st.header("1. Extrato bancário")

arquivo_extrato = st.file_uploader(
    "Selecione o extrato em Excel",
    type=["xlsx", "xls"],
    key="extrato"
)

# ------------------------------------------------------------
# UPLOAD ANEXO 4
# ------------------------------------------------------------

st.header("2. Anexo 4")

arquivo_anexo = st.file_uploader(
    "Selecione o Anexo 4 em Excel",
    type=["xlsx", "xls"],
    key="anexo"
)

# ------------------------------------------------------------
# PROCESSAMENTO
# ------------------------------------------------------------

if arquivo_extrato and arquivo_anexo:

    st.success(
        "Os dois arquivos foram selecionados."
    )

    if st.button(
        "🚀 Realizar cruzamento",
        type="primary",
        use_container_width=True
    ):

        try:

            # Ler primeira aba de cada arquivo

            df_extrato = pd.read_excel(
                arquivo_extrato,
                dtype=object
            )

            df_anexo = pd.read_excel(
                arquivo_anexo,
                dtype=object
            )

            with st.spinner(
                "Realizando cruzamento dos valores..."
            ):

                df_final, df_relatorio = cruzar_planilhas(
                    df_extrato,
                    df_anexo
                )

            st.success(
                "Cruzamento concluído!"
            )

            # ------------------------------------------------
            # INDICADORES
            # ------------------------------------------------

            total_linhas = len(df_final)

            total_com_op = (
                df_final["Ordem de Pagamento"]
                .astype(str)
                .str.strip()
                .ne("")
                .sum()
            )

            total_sem_op = total_linhas - total_com_op

            col1, col2, col3 = st.columns(3)

            col1.metric(
                "Linhas no extrato final",
                total_linhas
            )

            col2.metric(
                "Linhas com OP",
                int(total_com_op)
            )

            col3.metric(
                "Linhas sem OP",
                int(total_sem_op)
            )

            # ------------------------------------------------
            # VISUALIZAR EXTRATO
            # ------------------------------------------------

            st.subheader(
                "3. Extrato preenchido"
            )

            st.dataframe(
                df_final,
                use_container_width=True,
                hide_index=True
            )

            # ------------------------------------------------
            # VISUALIZAR RELATÓRIO
            # ------------------------------------------------

            st.subheader(
                "4. Relatório de conciliação"
            )

            st.dataframe(
                df_relatorio,
                use_container_width=True,
                hide_index=True
            )

            # ------------------------------------------------
            # GERAR ARQUIVO EXCEL
            # ------------------------------------------------

            excel_buffer = io.BytesIO()

            with pd.ExcelWriter(
                excel_buffer,
                engine="openpyxl"
            ) as writer:

                df_final.to_excel(
                    writer,
                    sheet_name="Extrato preenchido",
                    index=False
                )

                df_relatorio.to_excel(
                    writer,
                    sheet_name="Relatorio conciliacao",
                    index=False
                )

            excel_buffer.seek(0)

            st.download_button(
                label="📥 Baixar extrato preenchido e relatório",
                data=excel_buffer.getvalue(),
                file_name="Extrato_Cruzado_Anexo4.xlsx",
                mime=(
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                ),
                use_container_width=True
            )

        except Exception as erro:

            st.error(
                f"Erro durante o processamento: {erro}"
            )

else:

    st.warning(
        "Selecione o extrato e o Anexo 4 para iniciar."
    )
