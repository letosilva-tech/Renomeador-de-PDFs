
import streamlit as st
import pandas as pd
import re
import io
import zipfile
import unicodedata
from pypdf import PdfReader, PdfWriter


# ============================================================
# CONFIGURAÇÃO
# ============================================================

st.set_page_config(
    page_title="Organizador de PDFs",
    page_icon="📄",
    layout="wide"
)


# ============================================================
# FUNÇÕES
# ============================================================

def normalizar_cabecalho(valor):
    texto = unicodedata.normalize("NFKD", str(valor))
    texto = "".join(
        c for c in texto
        if not unicodedata.combining(c)
    )
    return re.sub(r"\s+", " ", texto).strip().lower()


def normalizar_valor(valor):
    if pd.isna(valor):
        return ""

    texto = str(valor).strip()
    texto = re.sub(r"\.0+$", "", texto)

    return re.sub(r"\D", "", texto)


def extrair_op_do_nome(nome_arquivo):
    nome = nome_arquivo.rsplit(".", 1)[0]
    encontrado = re.match(r"^\s*(\d+)", nome)

    return encontrado.group(1) if encontrado else ""


def extrair_op_do_texto(texto):
    if not texto:
        return ""

    texto = re.sub(r"\s+", " ", texto)

    padroes = [
        r"ordem\s+de\s+pagamento\s*[:\-]?\s*(\d+)",
        r"\bOP\s*[:\-]?\s*(\d+)",
        r"\bO\.?\s*P\.?\s*[:\-]?\s*(\d+)",
    ]

    for padrao in padroes:
        encontrado = re.search(
            padrao,
            texto,
            flags=re.IGNORECASE
        )

        if encontrado:
            return normalizar_valor(
                encontrado.group(1)
            )

    return ""


def criar_nome_arquivo(item, nome_original):
    item = str(item).strip()
    item = re.sub(r"\.0+$", "", item)

    return f"Item {item} - {nome_original}"


def tamanho_mb(conteudo):
    return len(conteudo) / (1024 * 1024)


def gerar_pdf_paginas(reader, paginas):
    writer = PdfWriter()

    for indice in paginas:
        writer.add_page(reader.pages[indice])

    buffer = io.BytesIO()
    writer.write(buffer)

    return buffer.getvalue()


def identificar_documentos(reader):
    documentos = []
    documento_atual = None

    for numero_pagina, pagina in enumerate(reader.pages):

        try:
            texto = pagina.extract_text() or ""
        except Exception:
            texto = ""

        op = extrair_op_do_texto(texto)

        if op:

            if documento_atual is not None:
                documentos.append(documento_atual)

            documento_atual = {
                "op": op,
                "paginas": [numero_pagina]
            }

        elif documento_atual is not None:

            documento_atual["paginas"].append(
                numero_pagina
            )

        else:

            documento_atual = {
                "op": "",
                "paginas": [numero_pagina]
            }

    if documento_atual is not None:
        documentos.append(documento_atual)

    return documentos


def buscar_item(df, numero_op):

    if not numero_op:
        return None

    correspondencia = df[
        df["OP_NORMALIZADA"] == numero_op
    ]

    if correspondencia.empty:
        return None

    return correspondencia.iloc[0]


def resultado_linha(
    arquivo,
    pagina_inicial="",
    pagina_final="",
    op="",
    item="",
    tamanho="",
    novo_nome="",
    status="",
    data_extrato="",
    pasta=""
):

    return {
        "Arquivo original": arquivo,
        "Página inicial": pagina_inicial,
        "Página final": pagina_final,
        "OP identificada": op,
        "Item": item,
        "Data do extrato": data_extrato,
        "Pasta de destino": pasta,
        "Tamanho MB": tamanho,
        "Novo nome": novo_nome,
        "Status": status
    }


# ============================================================
# TÍTULO
# ============================================================

st.title("📄 Organizador de PDFs por Dia e Item")

st.write(
    """
    O sistema identifica a Ordem de Pagamento no PDF,
    localiza o Item e a data correspondente no Excel
    e organiza os documentos automaticamente em pastas.

    A estrutura será organizada por dia do extrato
    e por Item, preservando o nome original dos PDFs.

    PDFs com vários anexos também são analisados
    para identificar e separar cada documento completo.
    """
)

st.divider()


# ============================================================
# 1 - EXTRATO EXCEL
# ============================================================

st.header("1️⃣ Enviar extrato bancário")

arquivo_excel = st.file_uploader(
    "Selecione o arquivo Excel",
    type=["xlsx", "xls"],
    key="arquivo_excel"
)

df = None

if arquivo_excel is not None:

    try:

        df_lido = pd.read_excel(
            arquivo_excel,
            dtype=str
        )

        df_lido.columns = [
            str(coluna).strip()
            for coluna in df_lido.columns
        ]

        coluna_op = "Ordem de Pagamento"
        coluna_item = "Item"

        mapa_cabecalhos = {
            normalizar_cabecalho(coluna): coluna
            for coluna in df_lido.columns
        }

        coluna_data = (
            mapa_cabecalhos.get("data balancete")
            or mapa_cabecalhos.get("data")
        )

        if coluna_op not in df_lido.columns:

            st.error(
                "A coluna Ordem de Pagamento não foi encontrada."
            )

        elif coluna_item not in df_lido.columns:

            st.error(
                "A coluna Item não foi encontrada."
            )

        elif coluna_data is None:

            st.error(
                "Não foi encontrada a coluna Data balancete ou Data."
            )

        else:

            df = df_lido.copy()

            df["OP_NORMALIZADA"] = (
                df[coluna_op].apply(normalizar_valor)
            )

            datas_convertidas = pd.to_datetime(
                df[coluna_data],
                dayfirst=True,
                errors="coerce"
            )

            df["DATA_FORMATADA"] = (
                datas_convertidas.dt.strftime("%d-%m-%Y")
            )

            st.success(
                f"Excel carregado: {arquivo_excel.name}"
            )

            st.write(
                f"**{len(df)} registros encontrados.**"
            )

            st.success(
                f"Coluna de data identificada: {coluna_data}"
            )

            st.subheader("Informações utilizadas")

            st.dataframe(
                df[
                    [
                        coluna_data,
                        coluna_op,
                        coluna_item
                    ]
                ],
                use_container_width=True,
                hide_index=True
            )

    except Exception as erro:

        st.error(
            f"Erro ao ler o Excel: {erro}"
        )


# ============================================================
# 2 - SELEÇÃO DOS PDFs
# ============================================================

if df is not None:

    st.divider()

    st.header("2️⃣ Selecionar PDFs")

    arquivos_pdf = st.file_uploader(
        "Selecione os PDFs que deseja organizar",
        type=["pdf"],
        accept_multiple_files=True,
        key="arquivos_pdf"
    )

    if arquivos_pdf:

        st.success(
            f"{len(arquivos_pdf)} PDF(s) selecionado(s)"
        )

        st.divider()

        st.header("3️⃣ Processar documentos")

        if st.button(
            "🚀 Organizar PDFs por Dia e Item",
            type="primary",
            use_container_width=True
        ):

            resultados = []
            arquivos_para_zip = []

            progresso = st.progress(0)

            total_arquivos = len(arquivos_pdf)

            # ====================================================
            # PROCESSAMENTO
            # ====================================================

            for indice_arquivo, arquivo_pdf in enumerate(
                arquivos_pdf
            ):

                nome_original = arquivo_pdf.name
                tamanho_original = 0

                try:

                    conteudo_original = (
                        arquivo_pdf.getvalue()
                    )

                    tamanho_original = tamanho_mb(
                        conteudo_original
                    )

                    reader = PdfReader(
                        io.BytesIO(conteudo_original)
                    )

                    quantidade_paginas = len(
                        reader.pages
                    )

                    # --------------------------------------------
                    # IDENTIFICAR OP
                    # --------------------------------------------

                    numero_op_nome = extrair_op_do_nome(
                        nome_original
                    )

                    if numero_op_nome:

                        documentos = [{
                            "op": numero_op_nome,
                            "paginas": list(
                                range(quantidade_paginas)
                            )
                        }]

                    else:

                        documentos = identificar_documentos(
                            reader
                        )

                    if not documentos:

                        resultados.append(
                            resultado_linha(
                                nome_original,
                                tamanho=round(
                                    tamanho_original, 2
                                ),
                                status="Nenhuma OP identificada"
                            )
                        )

                    else:

                        for documento in documentos:

                            numero_op = documento["op"]
                            paginas = documento["paginas"]

                            if not paginas:
                                continue

                            pagina_inicial = paginas[0] + 1
                            pagina_final = paginas[-1] + 1

                            if not numero_op:

                                resultados.append(
                                    resultado_linha(
                                        nome_original,
                                        pagina_inicial,
                                        pagina_final,
                                        tamanho=round(
                                            tamanho_original, 2
                                        ),
                                        status="Páginas sem OP identificada"
                                    )
                                )

                                continue

                            # ------------------------------------
                            # LOCALIZAR ITEM NO EXCEL
                            # ------------------------------------

                            linha = buscar_item(
                                df,
                                numero_op
                            )

                            if linha is None:

                                resultados.append(
                                    resultado_linha(
                                        nome_original,
                                        pagina_inicial,
                                        pagina_final,
                                        op=numero_op,
                                        tamanho=round(
                                            tamanho_original, 2
                                        ),
                                        status="OP não encontrada no Excel"
                                    )
                                )

                                continue

                            item = str(
                                linha["Item"]
                            ).strip()

                            data_extrato = linha.get(
                                "DATA_FORMATADA", ""
                            )

                            # ------------------------------------
                            # IDENTIFICAR DATA
                            # ------------------------------------

                            if (
                                pd.isna(data_extrato)
                                or str(data_extrato).strip()
                                in ("", "nan", "NaT")
                            ):

                                pasta_data = (
                                    "Data nao identificada"
                                )

                                data_extrato = (
                                    "Não identificada"
                                )

                            else:

                                pasta_data = (
                                    f"Dia {data_extrato}"
                                )

                            if item == "" or item.lower() == "nan":

                                resultados.append(
                                    resultado_linha(
                                        nome_original,
                                        pagina_inicial,
                                        pagina_final,
                                        op=numero_op,
                                        tamanho=round(
                                            tamanho_original, 2
                                        ),
                                        status="Item vazio"
                                    )
                                )

                                continue

                            # ------------------------------------
                            # GERAR PDF
                            # ------------------------------------

                            if (
                                len(paginas) == quantidade_paginas
                                and paginas == list(
                                    range(quantidade_paginas)
                                )
                            ):

                                conteudo_documento = (
                                    conteudo_original
                                )

                            else:

                                conteudo_documento = (
                                    gerar_pdf_paginas(
                                        reader,
                                        paginas
                                    )
                                )

                            tamanho_documento = tamanho_mb(
                                conteudo_documento
                            )

                            # ------------------------------------
                            # NOME DO ARQUIVO
                            # ------------------------------------

                            novo_nome = criar_nome_arquivo(
                                item,
                                nome_original
                            )

                            # ------------------------------------
                            # CRIAR ESTRUTURA DE PASTAS
                            # ------------------------------------

                            pasta_destino = (
                                f"{pasta_data}/Item {item}"
                            )

                            caminho_no_zip = (
                                f"{pasta_destino}/{novo_nome}"
                            )

                            arquivos_para_zip.append(
                                (
                                    caminho_no_zip,
                                    conteudo_documento
                                )
                            )

                            status_documento = (
                                "Encontrado"
                                if data_extrato != "Não identificada"
                                else "Encontrado, mas sem data válida"
                            )

                            resultados.append(
                                resultado_linha(
                                    nome_original,
                                    pagina_inicial,
                                    pagina_final,
                                    op=numero_op,
                                    item=item,
                                    tamanho=round(
                                        tamanho_documento, 2
                                    ),
                                    novo_nome=novo_nome,
                                    status=status_documento,
                                    data_extrato=data_extrato,
                                    pasta=pasta_destino
                                )
                            )

                except Exception as erro:

                    resultados.append(
                        resultado_linha(
                            nome_original,
                            tamanho=round(
                                tamanho_original, 2
                            ),
                            status=f"Erro: {erro}"
                        )
                    )

                progresso.progress(
                    (indice_arquivo + 1) / total_arquivos
                )

            # ====================================================
            # 4 - RESULTADOS
            # ====================================================

            st.divider()

            st.header("4️⃣ Resultado do processamento")

            df_resultados = pd.DataFrame(
                resultados
            )

            st.dataframe(
                df_resultados,
                use_container_width=True,
                hide_index=True
            )

            total = len(resultados)

            encontrados = sum(
                resultado["Status"].startswith("Encontrado")
                for resultado in resultados
            )

            problemas = total - encontrados

            col1, col2, col3 = st.columns(3)

            with col1:

                st.metric(
                    "Documentos processados",
                    total
                )

            with col2:

                st.metric(
                    "Encontrados",
                    encontrados
                )

            with col3:

                st.metric(
                    "Com problema",
                    problemas
                )

            # ====================================================
            # 5 - GERAR ZIP COM PASTAS
            # ====================================================

            if arquivos_para_zip:

                st.divider()

                st.header(
                    "5️⃣ Baixar PDFs organizados em pastas"
                )

                zip_buffer = io.BytesIO()

                with zipfile.ZipFile(
                    zip_buffer,
                    "w",
                    zipfile.ZIP_DEFLATED
                ) as zip_file:

                    nomes_utilizados = set()

                    for caminho_no_zip, conteudo in (
                        arquivos_para_zip
                    ):

                        caminho_final = caminho_no_zip
                        contador = 1

                        while caminho_final in nomes_utilizados:

                            pasta_e_nome = (
                                caminho_no_zip.rsplit("/", 1)
                            )

                            nome_original_zip = (
                                pasta_e_nome[-1]
                            )

                            nome_sem_extensao = (
                                nome_original_zip.rsplit(".", 1)[0]
                            )

                            extensao = (
                                "."
                                + nome_original_zip.rsplit(".", 1)[1]
                                if "." in nome_original_zip
                                else ""
                            )

                            caminho_final = (
                                f"{pasta_e_nome[0]}/"
                                f"{nome_sem_extensao} "
                                f"({contador}){extensao}"
                            )

                            contador += 1

                        nomes_utilizados.add(
                            caminho_final
                        )

                        zip_file.writestr(
                            caminho_final,
                            conteudo
                        )

                zip_buffer.seek(0)

                st.download_button(
                    label="📦 Baixar PDFs organizados por dia e item",
                    data=zip_buffer.getvalue(),
                    file_name=(
                        "Arquivos_Organizados_por_Dia_e_Item.zip"
                    ),
                    mime="application/zip",
                    use_container_width=True
                )

            # ====================================================
            # 6 - RELATÓRIO EXCEL
            # ====================================================

            if resultados:

                st.divider()

                st.header("6️⃣ Baixar relatório")

                excel_resultado = io.BytesIO()

                with pd.ExcelWriter(
                    excel_resultado,
                    engine="openpyxl"
                ) as writer:

                    df_resultados.to_excel(
                        writer,
                        index=False,
                        sheet_name="Resultado"
                    )

                excel_resultado.seek(0)

                st.download_button(
                    label="📊 Baixar relatório Excel",
                    data=excel_resultado.getvalue(),
                    file_name="Resultado_processamento.xlsx",
                    mime=(
                        "application/vnd.openxmlformats-officedocument."
                        "spreadsheetml.sheet"
                    ),
                    use_container_width=True
                )

            # ====================================================
            # 7 - MENSAGEM FINAL
            # ====================================================

            if encontrados == total and total > 0:

                st.success(
                    "Todos os documentos foram processados com sucesso!"
                )

            elif encontrados > 0:

                st.warning(
                    f"{encontrados} documento(s) processados e "
                    f"{problemas} precisam de verificação."
                )

            else:

                st.error(
                    "Nenhum documento foi relacionado ao Excel."
                )


# ============================================================
# RODAPÉ
# ============================================================

st.markdown(
    """
    <div style="
        text-align: center;
        color: #808080;
        font-size: 14px;
        padding: 20px 0;
        border-top: 1px solid #e0e0e0;
        margin-top: 30px;
    ">
        Desenvolvido por <strong>Leto Milton</strong> © 2026
    </div>
    """,
    unsafe_allow_html=True
)
