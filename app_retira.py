

import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib

st.set_page_config(
    page_title="Morelate - Controle de Retira",
    page_icon="🏪",
    layout="wide"
)

st.markdown("""
    <style>
    .header-card {
        background-color: #0B6E31;
        padding: 18px 15px 14px 15px;
        border-radius: 12px;
        text-align: center;
        margin-bottom: 20px;
        box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
    }
    .header-title {
        color: #FFFFFF;
        font-size: 26px;
        font-weight: 700;
        margin: 0;
    }
    .header-subtitle {
        color: #D9F2E2;
        font-size: 14px;
        margin-top: 4px;
    }
    div.stButton > button:first-child {
        background-color: #0B6E31;
        color: white;
        font-size: 16px;
        font-weight: bold;
        border-radius: 10px;
        padding: 10px 20px;
        border: none;
    }
    div.stButton > button:first-child:hover {
        background-color: #085224;
        color: white;
    }
    </style>
""", unsafe_allow_html=True)

def gerar_pin_requisicao(numero_req):
    chave_secreta = st.secrets.get("CHAVE_PIN_MORELATE", "MORELATE_SEGURANCA_2026")
    texto = f"{chave_secreta}_{str(numero_req).strip()}"
    hash_hex = hashlib.sha256(texto.encode()).hexdigest()
    pin_numerico = int(hash_hex[:8], 16) % 10000
    return f"{pin_numerico:04d}"

@st.cache_resource
def conectar_planilha_retira():
    base_url = "https://www." + "googleapis.com" + "/auth/"
    escopos = [base_url + "spreadsheets", base_url + "drive"]
    credenciais_dict = dict(st.secrets["connections"]["gsheets"])
    creds = Credentials.from_service_account_info(credenciais_dict, scopes=escopos)
    cliente = gspread.authorize(creds)
    
    planilha = cliente.open_by_key("1I3V8UxkeQyP1tO7TZIVbQk7HQrxv-FSsz5l3ChCMsV4")
    abas_existentes = [aba.title for aba in planilha.worksheets()]
    
    if "Retira_Conferidos" not in abas_existentes:
        aba_conf = planilha.add_worksheet(title="Retira_Conferidos", rows="3000", cols="12")
        aba_conf.append_row([
            "Requisicao", "Dt_Cadastro", "Cliente", "Transportador", 
            "Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia", "Data_Importacao"
        ])
    else:
        aba_conf = planilha.worksheet("Retira_Conferidos")
        
    if "Retira_Baixas" not in abas_existentes:
        aba_baixas = planilha.add_worksheet(title="Retira_Baixas", rows="3000", cols="10")
        aba_baixas.append_row([
            "Data_Hora_Retirada", "Requisicao", "Cliente", "Status",
            "Motivo_Cancelamento", "Tipo_Portador", "Dados_Portador_RG", 
            "PIN_Validado", "Atendente_Balcao", "Observacao"
        ])
    else:
        aba_baixas = planilha.worksheet("Retira_Baixas")
        
    return aba_conf, aba_baixas

# Bloco 2

def obter_serie_coluna(df, palavras_chave, padrao="-"):
    for col in df.columns:
        col_limpa = str(col).lower().replace(".", "").replace(" ", "").replace("º", "").replace("°", "")
        for chave in palavras_chave:
            if chave in col_limpa:
                serie = df[col].fillna(padrao).astype(str).str.strip()
                return serie.replace({"": padrao, "00/01/1900": padrao, "nan": padrao})
    return pd.Series([padrao] * len(df), index=df.index)

def processar_csv_jacsys(arquivo_csv):
    try:
        df = pd.read_csv(arquivo_csv, sep=";", encoding="utf-8-sig", dtype=str)
    except UnicodeDecodeError:
        arquivo_csv.seek(0)
        df = pd.read_csv(arquivo_csv, sep=";", encoding="latin1", dtype=str)
    
    df.columns = [str(c).strip() for c in df.columns]
    col_req = [c for c in df.columns if "Requisi" in c]
    col_req_nome = col_req[0] if col_req else df.columns[1]
    
    df = df.dropna(subset=[col_req_nome]).copy()
    df[col_req_nome] = df[col_req_nome].astype(str).str.strip()
    df = df[df[col_req_nome].str.isdigit()]
    
    transp = obter_serie_coluna(df, ["transportador"])
    df["Transportador_Limpo"] = transp
    df = df[df["Transportador_Limpo"].str.contains("RETIRA|BALCAO", case=False, na=False)]
    df = df.drop_duplicates(subset=[col_req_nome], keep="first")
    
    return pd.DataFrame({
        "Requisicao": df[col_req_nome],
        "Dt_Cadastro": obter_serie_coluna(df, ["dtcadastro", "cadastro"]),
        "Cliente": obter_serie_coluna(df, ["cliente"]),
        "Transportador": df["Transportador_Limpo"],
        "Separador": obter_serie_coluna(df, ["separador"]),
        "Fim_Separacao": obter_serie_coluna(df, ["fimsep"]),
        "Conferente": obter_serie_coluna(df, ["conferente"]),
        "Fim_Conferencia": obter_serie_coluna(df, ["fimconf"])
    })

def calcular_status_sla(row, agora_br):
    referencia = row.get("Data_Importacao", "-")
    if referencia == "-" or not referencia:
        referencia = row.get("Dt_Cadastro", "-")
    
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            dt_ref = datetime.strptime(str(referencia).strip(), fmt).replace(tzinfo=ZoneInfo("America/Sao_Paulo"))
            horas_passadas = (agora_br - dt_ref).total_seconds() / 3600.0
            if horas_passadas >= 24:
                return f"🚨 VENCIDO ({int(horas_passadas)}h)"
            elif horas_passadas >= 18:
                return f"⚠️ ATENÇÃO ({int(horas_passadas)}h / 24h)"
            else:
                return f"🟢 No Prazo ({int(horas_passadas)}h)"
        except ValueError:
            continue
    return "⚪ Sem horário"

st.markdown("""
    <div class="header-card">
        <p class="header-title">🏪 Controle de Retira & Balcão</p>
        <p class="header-subtitle">Painel de Pedidos Prontos, Segurança de Retirada e SLA Fiscal (24h)</p>
    </div>
""", unsafe_allow_html=True)

try:
    aba_conf, aba_baixas = conectar_planilha_retira()

    vals_conf = aba_conf.get_all_values()
    dados_conf = [dict(zip(vals_conf[0], r)) for r in vals_conf[1:]] if len(vals_conf) > 1 else []
    vals_baixas = aba_baixas.get_all_values()
    dados_baixas = [dict(zip(vals_baixas[0], r)) for r in vals_baixas[1:]] if len(vals_baixas) > 1 else []



except Exception as e:
    st.cache_resource.clear()
    st.error(f"Conexão interrompida. Clique no botão abaixo para reconectar. Detalhe: {e}")
    if st.button("🔄 Reconectar ao Google Sheets"):
        st.rerun()
    st.stop()

fuso_br = ZoneInfo("America/Sao_Paulo")
agora_br = datetime.now(fuso_br)
df_conf = pd.DataFrame(dados_conf)
df_baixas = pd.DataFrame(dados_baixas)

if not df_conf.empty:
    df_conf["Requisicao"] = df_conf["Requisicao"].astype(str).str.strip()
    for col_nova in ["Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia", "Dt_Cadastro", "Cliente", "Transportador", "Data_Importacao"]:
        if col_nova not in df_conf.columns:
            df_conf[col_nova] = "-"
        else:
            df_conf[col_nova] = df_conf[col_nova].astype(str).replace("", "-")
            
    reqs_baixadas = set(df_baixas["Requisicao"].astype(str).str.strip()) if not df_baixas.empty else set()
    df_pendentes = df_conf[~df_conf["Requisicao"].isin(reqs_baixadas)].copy()
    if not df_pendentes.empty:
        df_pendentes["Status_SLA"] = df_pendentes.apply(lambda r: calcular_status_sla(r, agora_br), axis=1)
else:
    df_pendentes = pd.DataFrame()

tab_painel, tab_baixa, tab_historico, tab_teste_pin = st.tabs([
    "🟢 Prontos para Retirar", 
    "✅ Registrar Retirada / Cancelamento", 
    "📋 Histórico do Balcão",
    "🧪 Simulador PIN (Testes)"
])

with tab_painel:
    qtd_criticos = df_pendentes["Status_SLA"].str.contains("ATENÇÃO|VENCIDO").sum() if (not df_pendentes.empty and "Status_SLA" in df_pendentes.columns) else 0

    col_m1, col_m2, col_m3, col_b = st.columns(4)
    col_m1.metric("📦 Aguardando Cliente", len(df_pendentes))
    col_m2.metric("⏰ Alerta Prazo 24h", qtd_criticos)
    col_m3.metric("✅ Concluídos no Balcão", len(df_baixas))
    with col_b:
        st.write("")
        if st.button("🔄 Atualizar Tela", use_container_width=True):
            st.rerun()

    if qtd_criticos > 0:
        st.error(f"🚨 ATENÇÃO FISCAL: Existem {qtd_criticos} pedido(s) perto de vencer ou acima do prazo de 24h! Contate o vendedor/cliente para retirada imediata ou cancelamento sem custos.")

    if not df_pendentes.empty:
        busca = st.text_input("🔍 Buscar por Requisição ou Nome do Cliente:")
        df_exibir = df_pendentes[
            df_pendentes["Requisicao"].str.contains(busca, case=False, na=False) |
            df_pendentes["Cliente"].str.contains(busca, case=False, na=False)
        ] if busca else df_pendentes.copy()
        
        tabela_balcao = df_exibir[[
            "Status_SLA", "Requisicao", "Dt_Cadastro", "Cliente", "Transportador",
            "Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia"
        ]].rename(columns={
            "Status_SLA": "Prazo Fiscal (24h)", "Requisicao": "Requisição",
            "Dt_Cadastro": "Data Pedido", "Cliente": "Cliente", "Transportador": "Modalidade",
            "Separador": "Separador", "Fim_Separacao": "Fim Separação",
            "Conferente": "Conferente", "Fim_Conferencia": "Fim Conferência"
        })
        st.dataframe(tabela_balcao.iloc[::-1], use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum pedido conferido aguardando retirada. Suba o CSV do Jacsys na barra lateral.")
with tab_baixa:
    if "enviando_retira" not in st.session_state:
        st.session_state.enviando_retira = False

    col_f1, col_f2 = st.columns(2)
    with col_f1:
        atendente = st.selectbox(
            "👤 Atendente do Balcão (Morelate):",
            ["Selecione...", "ATENDENTE 1", "ATENDENTE 2", "ATENDENTE 3", "SUPERVISOR LOGÍSTICA"]
        )
    with col_f2:
        modo_busca = st.radio(
            "Origem da Requisição:",
            ["Selecionar da Fila Pronta", "Digitar Manualmente (Urgência)"],
            horizontal=True
        )

    req_final = ""
    cliente_final = "Não identificado (Manual)"

    if modo_busca == "Selecionar da Fila Pronta" and not df_pendentes.empty:
        opcoes_req = ["Selecione o pedido..."] + [
            f"{row['Requisicao']} - {row['Cliente']}" for _, row in df_pendentes.iterrows()
        ]
        escolha = st.selectbox("📋 Selecione a Requisição Pronta:", opcoes_req)
        if escolha != "Selecione o pedido...":
            partes = escolha.split(" - ", 1)
            req_final = partes[0].strip()
            cliente_final = partes[1].strip() if len(partes) > 1 else "-"
    else:
        col_m_req, col_m_cli = st.columns(2)
        with col_m_req:
            req_final = st.text_input("📋 Nº da Requisição / NF:", placeholder="Ex: 105432").strip()
        with col_m_cli:
            cliente_final = st.text_input("🏢 Nome do Cliente (opcional):", placeholder="Ex: Auto Peças Silva").strip() or "Cliente Balcão"

    st.divider()
    status_balcao = st.radio(
        "📌 Status da Ocorrência no Balcão:",
        ["🟢 Retirada Concluída (OK)", "🔴 Cancelado no Balcão"],
        horizontal=True
    )

    motivo_cancelamento = "N/A"
    tipo_portador = "N/A"
    dados_portador = "N/A"
    pin_status = "Não exigido (Fase 1)"

    if status_balcao == "🟢 Retirada Concluída (OK)":
        st.subheader("🛡️ Conferência de Segurança e Portador")
        col_p1, col_p2 = st.columns(2)
        with col_p1:
            tipo_portador = st.radio(
                "🚚 Quem está retirando a mercadoria?",
                ["Próprio Cliente", "App (Uber / 99 / Lalamove)", "Motoboy Particular", "Transportadora"]
            )
        with col_p2:
            pin_digitado = st.text_input(
                "🔐 PIN de 4 dígitos (Opcional na Fase 1 / Testes):",
                max_chars=4, placeholder="Deixe em branco se não usado"
            ).strip()

            if pin_digitado and req_final:
                if pin_digitado == gerar_pin_requisicao(req_final):
                    st.success(f"✅ PIN {pin_digitado} VÁLIDO!")
                    pin_status = f"Validado ({pin_digitado})"
                else:
                    st.error("🚫 PIN INVÁLIDO! Verifique com o vendedor/cliente.")
                    pin_status = f"Inválido ({pin_digitado})"

        if tipo_portador != "Próprio Cliente":
            st.warning("⚠️ Obrigatório conferir documento oficial com foto (RG ou CNH) em mãos antes de liberar!")
            col_doc1, col_doc2 = st.columns(2)
            with col_doc1:
                nome_portador = st.text_input("🪪 Nome Completo do Portador (conforme documento):").strip()
            with col_doc2:
                rg_portador = st.text_input("🔢 Nº do RG ou CPF do Portador:").strip()
            dados_portador = f"{nome_portador.upper()} | DOC: {rg_portador}" if (nome_portador and rg_portador) else ""
        else:
            nome_comprador = st.text_input("🪪 Nome de quem retirou pelo cliente (opcional):").strip()
            dados_portador = nome_comprador.upper() if nome_comprador else "Próprio Cliente"
    else:
        st.subheader("⚠️ Registro de Cancelamento no Balcão")
        motivo_cancelamento = st.selectbox(
            "Selecione o Motivo Real do Cancelamento:",
            [
                "Selecione...",
                "Erro na nota / Preço / Boleto divergente (Jacsys)",
                "Peça errada / Divergência na separação",
                "Falta de estoque físico (Ruptura)",
                "Cliente desistiu / Comprou errado",
                "Problema no pagamento / Crédito não aprovado",
                "Demora no atendimento / Fila",
                "Prazo de 24h expirado / Não retirado"
            ]
        )

    observacao = st.text_area("📝 Observações complementares (opcional):", placeholder="Ex: Placa, detalhes da avaria...")
    st.write("")

    if st.button("✅ Confirmar Registro no Balcão", use_container_width=True, disabled=st.session_state.enviando_retira):
        if atendente == "Selecione...":
            st.error("❌ Selecione o nome do Atendente do Balcão.")
        elif not req_final or not req_final.isdigit():
            st.error("❌ Informe um número válido de Requisição / NF.")
        elif status_balcao == "🟢 Retirada Concluída (OK)" and tipo_portador != "Próprio Cliente" and not dados_portador:
            st.error("❌ Para terceiros, preencha obrigatoriamente o Nome Completo e o RG/CPF do portador!")
        elif status_balcao == "🔴 Cancelado no Balcão" and motivo_cancelamento == "Selecione...":
            st.error("❌ Selecione o Motivo Real do Cancelamento.")
        else:
            st.session_state.enviando_retira = True
            try:
                with st.spinner("Gravando registro no Google Sheets..."):
                    reqs_limpas = [str(r).replace(".0", "").strip() for r in aba_baixas.col_values(2)[1:]]
                    if req_final in reqs_limpas:
                        st.warning(f"⚠️ A Requisição {req_final} já possui registro no histórico!")
                    else:
                        agora_str = datetime.now(fuso_br).strftime("%d/%m/%Y %H:%M:%S")
                        aba_baixas.append_row([
                            agora_str, req_final, cliente_final, status_balcao,
                            motivo_cancelamento, tipo_portador, dados_portador,
                            pin_status, atendente, observacao.strip()
                        ], value_input_option="USER_ENTERED")
                        st.success(f"✅ Requisição {req_final} registrada com sucesso às {agora_str}!")
                        st.rerun()
            except Exception as erro:
                st.error(f"❌ Erro ao salvar no Google Sheets: {erro}")
            finally:
                st.session_state.enviando_retira = False

with tab_historico:
    if not df_baixas.empty:
        st.dataframe(df_baixas.iloc[::-1], use_container_width=True, hide_index=True)
    else:
        st.info("Nenhuma baixa ou cancelamento registrado no balcão ainda.")

with tab_teste_pin:
    st.subheader("🧪 Gerador / Simulador de PIN (Prévia da Fase 2)")
    req_sim = st.text_input("Digite o Nº da Requisição / NF para gerar o PIN:", placeholder="Ex: 105432")
    if req_sim and req_sim.isdigit():
        pin_gerado = gerar_pin_requisicao(req_sim)
        st.info(f"🔐 **PIN Oficial da Requisição {req_sim}:** `{pin_gerado}`")
        st.code(f"Olá! Seu pedido (Req/NF {req_sim}) está pronto na Morelate. Informe o PIN {pin_gerado} e apresente documento com foto no balcão.", language="text")

st.sidebar.header("⚙️ Atualização Jacsys (CSV)")
senha_input = st.sidebar.text_input("Senha de acesso:", type="password")
senha_correta = st.secrets.get("SENHA_BALCAO", "morelate2026")

if senha_input == senha_correta:
    st.sidebar.success("🔓 Acesso liberado!")
    arquivo_csv = st.sidebar.file_uploader("Subir CSV do Jacsys:", type=["csv"])
    if arquivo_csv is not None and st.sidebar.button("📤 Processar e Atualizar Fila", use_container_width=True):
        try:
            with st.spinner("Processando arquivo do Jacsys..."):
                df_novo = processar_csv_jacsys(arquivo_csv)
                reqs_ja_importadas = set(str(r).strip() for r in aba_conf.col_values(1)[1:])
                df_filtrada = df_novo[~df_novo["Requisicao"].isin(reqs_ja_importadas)].copy()
                if df_filtrada.empty:
                    st.sidebar.info("Todos os pedidos deste CSV já estavam na fila!")
                else:
                    df_filtrada["Data_Importacao"] = datetime.now(fuso_br).strftime("%d/%m/%Y %H:%M:%S")
                    linhas = df_filtrada[[
                        "Requisicao", "Dt_Cadastro", "Cliente", "Transportador",
                        "Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia", "Data_Importacao"
                    ]].values.tolist()
                    aba_conf.append_rows(linhas, value_input_option="USER_ENTERED")
                    st.sidebar.success(f"✅ {len(linhas)} novos pedidos adicionados!")
                    st.rerun()
        except Exception as e:
            st.sidebar.error(f"Erro ao ler CSV: {e}")
elif senha_input != "":
    st.sidebar.error("❌ Senha incorreta.")
