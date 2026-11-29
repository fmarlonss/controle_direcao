import hmac
import json
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Controle de Atas e Empenhos", page_icon="📑", layout="wide")

COLS = {
    "Atas": ["setor", "ata_numero", "processo", "inicio_vigencia", "cota", "fornecedor", "objeto", "codigo",
             "produto", "marca", "unidade", "quantidade", "valor_unitario", "valor_decreto", "validade", "status"],
    "Empenhos": ["numero_empenho", "ata_numero", "processo", "data_emissao", "codigo", "produto", "unidade",
                 "quantidade_empenhada", "valor_unitario", "valor_empenhado"],
    "Utilizados": ["uso_id", "numero_empenho", "data_utilizacao", "nota_fiscal", "data_nota_fiscal", "ata_numero", "fornecedor", "codigo",
                   "produto", "unidade", "quantidade_utilizada", "valor_unitario", "valor_utilizado"],
    "Usuarios": ["usuario", "senha", "perfil"],
    "Setores": ["setor"],
}
NUM = {"quantidade", "valor_unitario", "valor_decreto", "quantidade_empenhada", "valor_empenhado",
       "quantidade_utilizada", "valor_utilizado"}
DATES = {"inicio_vigencia", "validade", "data_emissao", "data_utilizacao", "data_nota_fiscal"}

st.markdown(
    """<style>
    .block-container {padding-top: 2rem;}
    div[data-testid="stMetric"] {background:#f5f7fb; border:1px solid #e3e8f2; padding:12px 16px; border-radius:12px;}
    div[data-testid="stMetricValue"] {font-size:1.35rem;}
    section[data-testid="stSidebar"] {border-right:1px solid #e3e8f2;}
    [data-testid="stSidebarNav"] a {border-radius:8px; padding:2px 6px;}
    </style>""",
    unsafe_allow_html=True,
)


# ----------------------------------------------------------------------------- utilidades
def hoje() -> date:
    return datetime.now(ZoneInfo("America/Fortaleza")).date()


def brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_d(v) -> str:
    d = pd.to_datetime(v, errors="coerce")
    return "—" if pd.isna(d) else d.strftime("%d/%m/%Y")


def validade_de(inicio: date) -> date:
    return (pd.Timestamp(inicio) + pd.DateOffset(years=1)).date()


def status_de(validade: str) -> str:
    return "Vigente" if hoje() <= date.fromisoformat(validade) else "Vencida"


def existe(df: pd.DataFrame, col: str, valor: str, ignorar: str = "") -> bool:
    """Verifica duplicidade ignorando maiúsculas/minúsculas e espaços nas pontas."""
    norm = lambda s: str(s).strip().casefold()
    return norm(valor) != "" and norm(valor) != norm(ignorar) and norm(valor) in {norm(x) for x in df[col]}


def money_cfg(cols):
    return {c: st.column_config.NumberColumn(format="R$ %.2f") for c in cols}


def show(df: pd.DataFrame, money=()):
    d = df.copy()
    for c in d.columns:
        if c in DATES:
            d[c] = pd.to_datetime(d[c], errors="coerce").dt.strftime("%d/%m/%Y")
    for c in money:
        if c in d.columns:
            d[c] = d[c].map(brl)
    st.dataframe(d, hide_index=True, width="stretch")


def flash(msg: str):
    st.session_state["flash"] = msg
    st.rerun()


def reset(prefix: str):
    for k in [k for k in st.session_state if k.startswith(prefix + "_")]:
        del st.session_state[k]


def concluir(key: str, msg: str):
    """Fecha o painel de ação da tabela `key` e mostra uma mensagem."""
    st.session_state[f"{key}_ver"] = st.session_state.get(f"{key}_ver", 0) + 1
    flash(msg)


# ----------------------------------------------------------------------------- tabela com coluna "Ação"
SEM_ACAO = "—"
ROTULOS = {"ver": "👁️ Consultar", "edit": "✏️ Editar", "del": "🗑️ Excluir"}


def tabela_acoes(df: pd.DataFrame, key: str, id_col: str, acoes=("ver", "edit", "del"), filtros=(), money=()):
    """Tabela filtrável com uma coluna 'Ação'. Retorna (acao, id) da linha escolhida, ou (None, None)."""
    cols = st.columns([2.4] + [1] * len(filtros))
    busca = cols[0].text_input("🔎 Buscar", key=f"{key}_q", placeholder="Digite qualquer termo para filtrar...")
    d = df.copy()
    for col, c in zip(filtros, cols[1:]):
        v = c.selectbox(col.replace("_", " ").capitalize(), ["Todos"] + sorted(df[col].astype(str).unique()),
                        key=f"{key}_f_{col}")
        if v != "Todos":
            d = d[d[col].astype(str) == v]
    if busca:
        d = d[d.astype(str).apply(lambda s: s.str.contains(busca, case=False, regex=False)).any(axis=1)]
    d = d.reset_index(drop=True)
    st.caption(f"{len(d)} registro(s) — use a coluna **Ação** para consultar, editar ou excluir.")
    if d.empty:
        st.info("Nenhum registro encontrado com os filtros atuais.")
        return None, None

    v = d.copy()
    for c in v.columns:
        if c in DATES:
            v[c] = pd.to_datetime(v[c], errors="coerce").dt.strftime("%d/%m/%Y")
    for c in money:
        if c in v.columns:
            v[c] = v[c].map(brl)
    v.insert(0, "Ação", SEM_ACAO)
    cfg = {"Ação": st.column_config.SelectboxColumn("Ação", options=[SEM_ACAO] + [ROTULOS[a] for a in acoes],
                                                     required=True, width="medium")}
    edkey = f"{key}_ed_{st.session_state.get(f'{key}_ver', 0)}_{hash(tuple(d[id_col]))}"
    st.data_editor(v, key=edkey, hide_index=True, width="stretch", num_rows="fixed",
                   disabled=[c for c in v.columns if c != "Ação"], column_config=cfg)

    edits = (st.session_state.get(edkey) or {}).get("edited_rows", {})
    escolhidas = [(int(i), r["Ação"]) for i, r in edits.items() if r.get("Ação", SEM_ACAO) != SEM_ACAO]
    if not escolhidas:
        return None, None
    pos, rot = escolhidas[-1]  # a última ação escolhida
    inv = {x: k for k, x in ROTULOS.items()}
    return inv[rot], d.loc[pos, id_col]


def info_box(campos, por_linha=3):
    """Quadro somente leitura com pares (rótulo, valor)."""
    with st.container(border=True):
        for i in range(0, len(campos), por_linha):
            linha = campos[i:i + por_linha]
            for col, (rotulo, valor) in zip(st.columns(por_linha), linha):
                col.markdown(f":gray[{rotulo}]  \n**{valor if str(valor).strip() else '—'}**")


def topo_painel(titulo: str, key: str):
    c1, c2 = st.columns([6, 1])
    c1.subheader(titulo)
    if c2.button("✖ Fechar", key=f"{key}_close", width="stretch"):
        st.session_state[f"{key}_ver"] = st.session_state.get(f"{key}_ver", 0) + 1
        st.rerun()


# ----------------------------------------------------------------------------- API (Apps Script)
def api(action: str, sheet: str, **kw):
    payload = {"token": st.secrets["API_TOKEN"], "action": action, "sheet": sheet, **kw}
    r = requests.post(st.secrets["APPS_SCRIPT_URL"], data=json.dumps(payload),
                      headers={"Content-Type": "text/plain"}, timeout=60)
    r.raise_for_status()
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(j.get("error", "Erro desconhecido na API"))
    return j.get("data")


@st.cache_data(ttl=60, show_spinner="Carregando dados da planilha...")
def load(sheet: str) -> pd.DataFrame:
    df = pd.DataFrame(api("list", sheet) or [], columns=COLS[sheet])
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0) if c in NUM else df[c].fillna("").astype(str)
    return df


def atas_df() -> pd.DataFrame:
    df = load("Atas").copy()
    if not df.empty:
        df["status"] = df["validade"].map(status_de)  # status sempre recalculado pela data atual
    return df


def write(action: str, sheet: str, **kw):
    api(action, sheet, **kw)
    load.clear()


# ----------------------------------------------------------------------------- login
def login() -> bool:
    if st.session_state.get("auth"):
        return True
    _, c, _ = st.columns([1, 1.2, 1])
    with c:
        st.markdown("## 📑 Controle de Atas e Empenhos")
        with st.form("login"):
            u = st.text_input("Usuário")
            p = st.text_input("Senha", type="password")
            ok = st.form_submit_button("Entrar", type="primary", width="stretch")
        if ok:
            try:
                users = pd.DataFrame(api("list", "Usuarios") or [], columns=COLS["Usuarios"]).fillna("").astype(str)
            except (requests.RequestException, RuntimeError) as err:
                st.error(f"Falha ao acessar a planilha: {err}")
                return False
            m = users[users["usuario"].str.strip().str.lower() == u.strip().lower()]
            if not m.empty and hmac.compare_digest(m.iloc[0]["senha"].encode(), p.encode()):
                st.session_state["auth"] = m.iloc[0]["usuario"]
                st.session_state["perfil"] = m.iloc[0]["perfil"] or "comum"
                st.rerun()
            st.error("Usuário ou senha inválidos.")
    return False


# ----------------------------------------------------------------------------- ATAS
def new_item(v=None):
    v = v or {}
    return {"uid": uuid.uuid4().hex[:8], "codigo": v.get("codigo", ""), "produto": v.get("produto", ""),
            "marca": v.get("marca", ""), "unidade": v.get("unidade", ""),
            "quantidade": int(v.get("quantidade", 1)), "valor_unitario": float(v.get("valor_unitario", 0.0))}


def ata_form(prefix, ini=None, items=None, lock_numero=False):
    ini = ini or {}
    K = lambda n: f"{prefix}_{n}"
    if K("items") not in st.session_state:
        st.session_state[K("items")] = [new_item(i) for i in items] if items else [new_item()]

    setores = sorted(s for s in load("Setores")["setor"] if s)
    if ini.get("setor") and ini["setor"] not in setores:
        setores.append(ini["setor"])

    c1, c2, c3 = st.columns(3)
    setor = c1.selectbox("Setor responsável pela elaboração *", setores,
                         index=setores.index(ini["setor"]) if ini.get("setor") in setores else None,
                         placeholder="Selecione o setor...", key=K("setor"))
    if not setores:
        c1.warning("Nenhum setor cadastrado. Peça a um administrador para cadastrar em **Setores**.")
    numero = c2.text_input("Número da ata *", ini.get("ata_numero", ""), key=K("num"), disabled=lock_numero).strip()
    duplicada = (not lock_numero) and existe(load("Atas"), "ata_numero", numero)
    if duplicada:
        c2.error("⚠️ Já existe uma ata com este número.")
    processo = c3.text_input("Número do processo *", ini.get("processo", ""), key=K("proc")).strip()

    c4, c5, c6 = st.columns([1, 1, 2])
    inicio = c4.date_input("Início de vigência *",
                           pd.to_datetime(ini["inicio_vigencia"]).date() if ini else hoje(),
                           format="DD/MM/YYYY", key=K("ini"))
    cota = c5.text_input("Cota", ini.get("cota", ""), key=K("cota")).strip()
    fornecedor = c6.text_input("Fornecedor *", ini.get("fornecedor", ""), key=K("forn")).strip()
    objeto = st.text_input("Objeto *", ini.get("objeto", ""), key=K("obj"), max_chars=200,
                           placeholder="Descrição resumida do objeto").strip()

    st.markdown("##### Itens da ata")
    w = [1.2, 3, 1.6, 1, 1, 1.4, 1.5, 0.5]
    for col, t in zip(st.columns(w), ["Código", "Produto", "Marca", "Unidade", "Qtd.", "Valor unit. (R$)",
                                      "Valor decreto", ""]):
        col.caption(t)
    itens, lst = [], st.session_state[K("items")]
    for it in lst:
        u, cs = it["uid"], st.columns(w)
        cod = cs[0].text_input("c", it["codigo"], key=K(f"{u}_c"), label_visibility="collapsed").strip()
        prod = cs[1].text_input("p", it["produto"], key=K(f"{u}_p"), label_visibility="collapsed").strip()
        marca = cs[2].text_input("m", it["marca"], key=K(f"{u}_m"), label_visibility="collapsed").strip()
        un = cs[3].text_input("u", it["unidade"], key=K(f"{u}_u"), label_visibility="collapsed").strip()
        qtd = cs[4].number_input("q", min_value=1, step=1, value=it["quantidade"], key=K(f"{u}_q"),
                                 label_visibility="collapsed")
        vu = cs[5].number_input("v", min_value=0.0, step=0.01, format="%.2f", value=it["valor_unitario"],
                                key=K(f"{u}_v"), label_visibility="collapsed")
        cs[6].markdown(f"**{brl(qtd * vu)}**")
        if cs[7].button("🗑️", key=K(f"{u}_rm"), disabled=len(lst) == 1, help="Remover item"):
            st.session_state[K("items")] = [x for x in lst if x["uid"] != u]
            st.rerun()
        itens.append(dict(codigo=cod, produto=prod, marca=marca, unidade=un, quantidade=int(qtd),
                          valor_unitario=float(vu)))

    if st.button("➕ Adicionar item", key=K("add")):
        st.session_state[K("items")].append(new_item())
        st.rerun()

    val = validade_de(inicio)
    m1, m2, m3 = st.columns(3)
    m1.metric("Valor total da ata", brl(sum(i["quantidade"] * i["valor_unitario"] for i in itens)))
    m2.metric("Validade (1 ano após o início)", val.strftime("%d/%m/%Y"))
    m3.metric("Status", status_de(val.isoformat()))

    if not st.button("💾 Salvar ata", type="primary", key=K("save"), disabled=duplicada):
        return None
    codigos = [i["codigo"] for i in itens]
    if not all([setor, numero, processo, fornecedor, objeto]):
        st.error("Preencha setor, número da ata, processo, fornecedor e objeto.")
    elif any(not i["codigo"] or not i["produto"] or not i["unidade"] for i in itens):
        st.error("Todos os itens precisam de código, produto e unidade.")
    elif len(set(codigos)) != len(codigos):
        st.error("Há códigos de produto repetidos na ata.")
    elif any(i["valor_unitario"] <= 0 for i in itens):
        st.error("O valor unitário deve ser maior que zero.")
    else:
        rows = [dict(setor=setor, ata_numero=numero, processo=processo, inicio_vigencia=inicio.isoformat(),
                     cota=cota, fornecedor=fornecedor, objeto=objeto, **i,
                     valor_decreto=round(i["quantidade"] * i["valor_unitario"], 2),
                     validade=val.isoformat(), status=status_de(val.isoformat())) for i in itens]
        return {"numero": numero, "rows": rows}
    return None


def page_atas():
    st.title("Atas de Registro de Preço")
    t1, t2 = st.tabs(["📋 Consultar", "➕ Nova ata"])
    df, emp = atas_df(), load("Empenhos")

    with t2:
        res = ata_form("new")
        if res:
            if existe(df, "ata_numero", res["numero"]):
                st.error("⚠️ Já existe uma ata com este número. Cadastro não realizado.")
            else:
                write("append", "Atas", rows=res["rows"])
                reset("new")
                flash("Ata cadastrada com sucesso!")

    with t1:
        if df.empty:
            st.info("Nenhuma ata cadastrada.")
            return
        r = df.groupby("ata_numero", sort=False).agg(
            setor=("setor", "first"), processo=("processo", "first"), fornecedor=("fornecedor", "first"),
            inicio_vigencia=("inicio_vigencia", "first"), validade=("validade", "first"), status=("status", "first"),
            cota=("cota", "first"), objeto=("objeto", "first"), itens=("codigo", "count"),
            valor_total=("valor_decreto", "sum")).reset_index()
        r = r[["setor", "ata_numero", "processo", "fornecedor", "inicio_vigencia", "validade", "status", "cota",
               "objeto", "itens", "valor_total"]]
        acao, sel = tabela_acoes(r, "atas", "ata_numero", filtros=("setor", "status", "fornecedor"),
                                 money=["valor_total"])
        if not acao:
            return
        sub = df[df["ata_numero"] == sel]
        empenhado = emp[emp["ata_numero"] == sel].groupby("codigo")["quantidade_empenhada"].sum()
        with st.container(border=True):
            topo_painel(f"{ROTULOS[acao]} — Ata {sel}", "atas")
            if acao == "ver":
                x = sub.iloc[0]
                c = st.columns(3)
                c[0].markdown(f"**Setor:** {x.setor}\n\n**Fornecedor:** {x.fornecedor}")
                c[1].markdown(f"**Processo:** {x.processo}\n\n**Cota:** {x.cota or '—'}")
                c[2].markdown(f"**Vigência:** {fmt_d(x.inicio_vigencia)} a {fmt_d(x.validade)}\n\n**Status:** {x.status}")
                st.markdown(f"**Objeto:** {x.objeto}")
                it = sub[["codigo", "produto", "marca", "unidade", "quantidade", "valor_unitario",
                          "valor_decreto"]].copy()
                it["quantidade"] = it["quantidade"].astype(int)
                it["qtd_empenhada"] = it["codigo"].map(empenhado).fillna(0).astype(int)
                it["saldo_qtd"] = it["quantidade"] - it["qtd_empenhada"]
                show(it, money=["valor_unitario", "valor_decreto"])
            elif acao == "edit":
                items = sub[["codigo", "produto", "marca", "unidade", "quantidade", "valor_unitario"]].to_dict("records")
                res = ata_form(f"edit_{sel}", sub.iloc[0].to_dict(), items, lock_numero=True)
                if res:
                    novo = {i["codigo"]: i["quantidade"] for i in res["rows"]}
                    erro = [f"{c} (empenhado: {int(q)})" for c, q in empenhado.items() if novo.get(c, 0) < q]
                    if erro:
                        st.error("Quantidade da ata não pode ficar abaixo do já empenhado: " + ", ".join(erro))
                    else:
                        write("replace_where", "Atas", field="ata_numero", value=sel, rows=res["rows"])
                        reset(f"edit_{sel}")
                        concluir("atas", "Ata atualizada!")
            else:
                if (emp["ata_numero"] == sel).any():
                    st.warning("Esta ata possui empenhos. Exclua os empenhos antes de excluí-la.")
                else:
                    st.warning(f"Você está prestes a excluir a ata **{sel}** e todos os seus itens.")
                    if st.checkbox("Confirmo a exclusão", key=f"delchk_{sel}") and \
                            st.button("🗑️ Excluir ata", type="primary"):
                        write("delete_where", "Atas", field="ata_numero", value=sel)
                        concluir("atas", "Ata excluída.")


# ----------------------------------------------------------------------------- tabela de quantidades
def qty_table(base: pd.DataFrame, qty_col: str, key: str, label: str) -> pd.DataFrame:
    d, ordem = base.copy(), []
    rotulos = {"valor_unitario": "valor_unitario (R$)", "saldo_valor": "saldo_valor (R$)"}
    for c in base.columns:
        if c in rotulos:
            d[rotulos[c]] = base[c].map(brl)  # texto formatado; a coluna numérica fica oculta
            ordem.append(rotulos[c])
        else:
            ordem.append(c)
    ed = st.data_editor(
        d, key=key, hide_index=True, width="stretch", column_order=ordem,
        disabled=[c for c in d.columns if c != qty_col],
        column_config={qty_col: st.column_config.NumberColumn(label, min_value=0, step=1, format="%d")})
    return ed[list(base.columns)]


# ----------------------------------------------------------------------------- EMPENHOS
def empenho_form(prefix, ini=None, cur=None):
    ini, cur = ini or {}, cur or {}
    editing = bool(ini)
    atas, emp = atas_df(), load("Empenhos")
    opts = sorted(atas[atas["status"] == "Vigente"]["ata_numero"].unique())
    if editing and ini["ata_numero"] not in opts:
        opts.append(ini["ata_numero"])
    if not opts:
        st.info("Não há atas vigentes para empenhar.")
        return None

    c1, c2, c3, c4 = st.columns(4)
    numero = c1.text_input("Nota de empenho *", ini.get("numero_empenho", ""), key=f"{prefix}_num",
                           disabled=editing).strip()
    duplicado = (not editing) and existe(emp, "numero_empenho", numero)
    if duplicado:
        c1.error("⚠️ Já existe um empenho com este número.")
    ata = c2.selectbox("Ata *", opts, index=opts.index(ini["ata_numero"]) if editing else 0,
                       key=f"{prefix}_ata", disabled=editing)
    processo = c3.text_input("Processo (opcional)", ini.get("processo", ""), key=f"{prefix}_proc").strip()
    data = c4.date_input("Data de emissão *",
                         pd.to_datetime(ini["data_emissao"]).date() if editing else hoje(),
                         format="DD/MM/YYYY", key=f"{prefix}_data")

    itens = atas[atas["ata_numero"] == ata].reset_index(drop=True)
    d0 = itens.iloc[0]
    valor_ata = float(itens["valor_decreto"].sum())
    empenhado_ata = float(emp.loc[emp["ata_numero"] == ata, "valor_empenhado"].sum())
    info_box([("Cota", d0["cota"]), ("Validade", fmt_d(d0["validade"])), ("Status", d0["status"]),
              ("Objeto", d0["objeto"]), ("Valor da ata", brl(valor_ata)),
              ("Saldo a empenhar da ata", brl(valor_ata - empenhado_ata))])
    ja = emp[(emp["ata_numero"] == ata) & (emp["numero_empenho"] != ini.get("numero_empenho", ""))] \
        .groupby("codigo")["quantidade_empenhada"].sum()
    base = pd.DataFrame({
        "codigo": itens["codigo"], "produto": itens["produto"], "unidade": itens["unidade"],
        "saldo_ata": (itens["quantidade"] - itens["codigo"].map(ja).fillna(0)).astype(int),
        "valor_unitario": itens["valor_unitario"],
        "qtd_empenhar": itens["codigo"].map(lambda c: int(cur.get(c, 0))),
    })
    st.caption("Informe apenas a quantidade empenhada de cada material.")
    ed = qty_table(base, "qtd_empenhar", f"{prefix}_{ata}_tbl", "Qtd. a empenhar")
    st.metric("Valor desta nota de empenho", brl(float((ed["qtd_empenhar"] * ed["valor_unitario"]).sum())))

    if not st.button("💾 Salvar empenho", type="primary", key=f"{prefix}_save", disabled=duplicado):
        return None
    ed = ed[ed["qtd_empenhar"] > 0]
    if not numero:
        st.error("Informe o número da nota de empenho.")
    elif ed.empty:
        st.error("Informe a quantidade de ao menos um material.")
    elif (ed["qtd_empenhar"] > ed["saldo_ata"]).any():
        st.error("Há quantidade empenhada maior que o saldo disponível na ata.")
    else:
        rows = [dict(numero_empenho=numero, ata_numero=ata, processo=processo, data_emissao=data.isoformat(),
                     codigo=r.codigo, produto=r.produto, unidade=r.unidade, quantidade_empenhada=int(r.qtd_empenhar),
                     valor_unitario=float(r.valor_unitario),
                     valor_empenhado=round(int(r.qtd_empenhar) * float(r.valor_unitario), 2))
                for r in ed.itertuples()]
        return {"numero": numero, "rows": rows}
    return None


def page_empenhos():
    st.title("Notas de Empenho")
    t1, t2 = st.tabs(["📋 Consultar", "➕ Novo empenho"])
    emp, uso, atas = load("Empenhos"), load("Utilizados"), load("Atas")

    with t2:
        res = empenho_form("enew")
        if res:
            if existe(emp, "numero_empenho", res["numero"]):
                st.error("⚠️ Já existe um empenho com este número. Cadastro não realizado.")
            else:
                write("append", "Empenhos", rows=res["rows"])
                reset("enew")
                flash("Empenho cadastrado!")

    with t1:
        if emp.empty:
            st.info("Nenhum empenho cadastrado.")
            return
        e = emp.groupby("numero_empenho", sort=False).agg(
            ata_numero=("ata_numero", "first"), processo=("processo", "first"),
            data_emissao=("data_emissao", "first"), itens=("codigo", "count"),
            valor_empenhado=("valor_empenhado", "sum")).reset_index()
        e["fornecedor"] = e["ata_numero"].map(atas.drop_duplicates("ata_numero").set_index("ata_numero")["fornecedor"]).fillna("—")
        e["utilizado"] = e["numero_empenho"].map(uso.groupby("numero_empenho")["valor_utilizado"].sum()).fillna(0)
        e["saldo"] = e["valor_empenhado"] - e["utilizado"]
        e = e[["numero_empenho", "ata_numero", "fornecedor", "processo", "data_emissao", "itens",
               "valor_empenhado", "utilizado", "saldo"]]
        acao, sel = tabela_acoes(e, "emp", "numero_empenho", filtros=("ata_numero", "fornecedor"),
                                 money=["valor_empenhado", "utilizado", "saldo"])
        if not acao:
            return
        sub = emp[emp["numero_empenho"] == sel]
        usado = uso[uso["numero_empenho"] == sel].groupby("codigo")["quantidade_utilizada"].sum()
        with st.container(border=True):
            topo_painel(f"{ROTULOS[acao]} — Empenho {sel}", "emp")
            if acao == "ver":
                x = sub.iloc[0]
                st.markdown(f"**Ata:** {x.ata_numero} &nbsp;|&nbsp; **Processo:** {x.processo or '—'} "
                            f"&nbsp;|&nbsp; **Emissão:** {fmt_d(x.data_emissao)}")
                it = sub[["codigo", "produto", "unidade", "quantidade_empenhada", "valor_unitario",
                          "valor_empenhado"]].copy()
                it["quantidade_empenhada"] = it["quantidade_empenhada"].astype(int)
                it["qtd_utilizada"] = it["codigo"].map(usado).fillna(0).astype(int)
                it["saldo_qtd"] = it["quantidade_empenhada"] - it["qtd_utilizada"]
                show(it, money=["valor_unitario", "valor_empenhado"])
            elif acao == "edit":
                cur = dict(zip(sub["codigo"], sub["quantidade_empenhada"]))
                res = empenho_form(f"eedit_{sel}", sub.iloc[0].to_dict(), cur)
                if res:
                    novo = {i["codigo"]: i["quantidade_empenhada"] for i in res["rows"]}
                    erro = [c for c, q in usado.items() if novo.get(c, 0) < q]
                    if erro:
                        st.error("Quantidade menor que a já utilizada nos itens: " + ", ".join(erro))
                    else:
                        write("replace_where", "Empenhos", field="numero_empenho", value=sel, rows=res["rows"])
                        reset(f"eedit_{sel}")
                        concluir("emp", "Empenho atualizado!")
            else:
                if (uso["numero_empenho"] == sel).any():
                    st.warning("Este empenho possui utilizações. Exclua-as antes.")
                else:
                    st.warning(f"Você está prestes a excluir o empenho **{sel}**.")
                    if st.checkbox("Confirmo a exclusão", key=f"edel_{sel}") and \
                            st.button("🗑️ Excluir empenho", type="primary"):
                        write("delete_where", "Empenhos", field="numero_empenho", value=sel)
                        concluir("emp", "Empenho excluído.")


# ----------------------------------------------------------------------------- UTILIZADOS
def uso_form(prefix, ini=None, cur=None):
    ini, cur = ini or {}, cur or {}
    editing = bool(ini)
    emp, uso, atas = load("Empenhos"), load("Utilizados"), load("Atas")
    nums = sorted(emp["numero_empenho"].unique())
    if not nums:
        st.info("Cadastre um empenho primeiro.")
        return None

    c1, c2, c3, c4 = st.columns([1.3, 1, 1, 1])
    num = c1.selectbox("Número do empenho *", nums, index=nums.index(ini["numero_empenho"]) if editing else 0,
                       key=f"{prefix}_num", disabled=editing)
    data = c2.date_input("Data da utilização *",
                         pd.to_datetime(ini["data_utilizacao"]).date() if editing else hoje(),
                         format="DD/MM/YYYY", key=f"{prefix}_data")
    nf = c3.text_input("Nota fiscal *", ini.get("nota_fiscal", ""), key=f"{prefix}_nf").strip()
    data_nf = c4.date_input("Data da nota fiscal *",
                            pd.to_datetime(ini["data_nota_fiscal"]).date() if ini.get("data_nota_fiscal") else hoje(),
                            format="DD/MM/YYYY", key=f"{prefix}_dnf")
    itens = emp[emp["numero_empenho"] == num].reset_index(drop=True)
    ata = itens.loc[0, "ata_numero"]
    forn = atas.loc[atas["ata_numero"] == ata, "fornecedor"].iloc[0] if (atas["ata_numero"] == ata).any() else "—"
    da = atas[atas["ata_numero"] == ata]
    da = da.iloc[0] if not da.empty else None
    info_box([("Nº da ata", ata), ("Validade da ata", fmt_d(da["validade"]) if da is not None else "—"),
              ("Cota", da["cota"] if da is not None else "—"),
              ("Processo da ata", da["processo"] if da is not None else "—"),
              ("Valor do empenho", brl(float(itens["valor_empenhado"].sum()))),
              ("Processo do empenho", itens.loc[0, "processo"]),
              ("Fornecedor", forn)])

    ja = uso[(uso["numero_empenho"] == num) & (uso["uso_id"] != ini.get("uso_id", ""))] \
        .groupby("codigo")["quantidade_utilizada"].sum()
    ja_c = itens["codigo"].map(ja).fillna(0)
    saldo_q = (itens["quantidade_empenhada"] - ja_c).astype(int)
    base = pd.DataFrame({
        "codigo": itens["codigo"], "produto": itens["produto"], "unidade": itens["unidade"],
        "qtd_empenhada": itens["quantidade_empenhada"].astype(int), "ja_utilizado": ja_c.astype(int),
        "saldo_qtd": saldo_q, "valor_unitario": itens["valor_unitario"],
        "saldo_valor": saldo_q * itens["valor_unitario"],
        "qtd_utilizar": itens["codigo"].map(lambda c: int(cur.get(c, 0))),
    })
    ed = qty_table(base, "qtd_utilizar", f"{prefix}_{num}_tbl", "Qtd. utilizada")
    usar = float((ed["qtd_utilizar"] * ed["valor_unitario"]).sum())
    m1, m2, m3 = st.columns(3)
    m1.metric("Saldo do empenho (antes)", brl(float(base["saldo_valor"].sum())))
    m2.metric("Valor desta utilização", brl(usar))
    m3.metric("Saldo do empenho (depois)", brl(float(base["saldo_valor"].sum()) - usar))

    if not st.button("💾 Salvar utilização", type="primary", key=f"{prefix}_save"):
        return None
    ed = ed[ed["qtd_utilizar"] > 0]
    if not nf:
        st.error("Informe o número da nota fiscal.")
    elif ed.empty:
        st.error("Informe a quantidade utilizada de ao menos um material.")
    elif (ed["qtd_utilizar"] > ed["saldo_qtd"]).any():
        st.error("Há quantidade utilizada maior que o saldo disponível no empenho.")
    else:
        uid = ini.get("uso_id") or uuid.uuid4().hex[:10]
        rows = [dict(uso_id=uid, numero_empenho=num, data_utilizacao=data.isoformat(), nota_fiscal=nf,
                     data_nota_fiscal=data_nf.isoformat(), ata_numero=ata,
                     fornecedor=forn, codigo=r.codigo, produto=r.produto, unidade=r.unidade,
                     quantidade_utilizada=int(r.qtd_utilizar), valor_unitario=float(r.valor_unitario),
                     valor_utilizado=round(int(r.qtd_utilizar) * float(r.valor_unitario), 2))
                for r in ed.itertuples()]
        return {"uso_id": uid, "rows": rows}
    return None


def page_utilizados():
    st.title("Utilização dos Empenhos")
    t1, t2 = st.tabs(["📋 Consultar", "➕ Nova utilização"])
    uso = load("Utilizados")

    with t2:
        res = uso_form("unew")
        if res:
            write("append", "Utilizados", rows=res["rows"])
            reset("unew")
            flash("Utilização registrada!")

    with t1:
        if uso.empty:
            st.info("Nenhuma utilização registrada.")
            return
        u = uso.groupby("uso_id", sort=False).agg(
            numero_empenho=("numero_empenho", "first"), ata_numero=("ata_numero", "first"),
            fornecedor=("fornecedor", "first"), data_utilizacao=("data_utilizacao", "first"),
            nota_fiscal=("nota_fiscal", "first"), data_nota_fiscal=("data_nota_fiscal", "first"),
            itens=("codigo", "count"), valor_utilizado=("valor_utilizado", "sum")).reset_index()
        acao, sel = tabela_acoes(u, "uso", "uso_id", filtros=("numero_empenho", "fornecedor"),
                                 money=["valor_utilizado"])
        if not acao:
            return
        sub = uso[uso["uso_id"] == sel]
        with st.container(border=True):
            topo_painel(f"{ROTULOS[acao]} — Utilização {sel}", "uso")
            if acao == "ver":
                x = sub.iloc[0]
                st.markdown(f"**Empenho:** {x.numero_empenho} &nbsp;|&nbsp; **Ata:** {x.ata_numero} "
                            f"&nbsp;|&nbsp; **Fornecedor:** {x.fornecedor} &nbsp;|&nbsp; "
                            f"**Data:** {fmt_d(x.data_utilizacao)} &nbsp;|&nbsp; **Nota fiscal:** {x.nota_fiscal or '—'} "
                            f"({fmt_d(x.data_nota_fiscal)})")
                it = sub[["codigo", "produto", "unidade", "quantidade_utilizada", "valor_unitario",
                          "valor_utilizado"]].copy()
                it["quantidade_utilizada"] = it["quantidade_utilizada"].astype(int)
                show(it, money=["valor_unitario", "valor_utilizado"])
            elif acao == "edit":
                res = uso_form(f"uedit_{sel}", sub.iloc[0].to_dict(),
                               dict(zip(sub["codigo"], sub["quantidade_utilizada"])))
                if res:
                    write("replace_where", "Utilizados", field="uso_id", value=sel, rows=res["rows"])
                    reset(f"uedit_{sel}")
                    concluir("uso", "Utilização atualizada!")
            else:
                st.warning("Você está prestes a excluir esta utilização. O saldo do empenho será restabelecido.")
                if st.checkbox("Confirmo a exclusão", key=f"udel_{sel}") and \
                        st.button("🗑️ Excluir utilização", type="primary"):
                    write("delete_where", "Utilizados", field="uso_id", value=sel)
                    concluir("uso", "Utilização excluída.")


# ----------------------------------------------------------------------------- SETORES (admin)
def page_setores():
    st.title("Setores")
    st.caption("Lista usada no campo “Setor responsável pela elaboração” das atas.")
    df = load("Setores")
    df = df[df["setor"] != ""]
    t1, t2 = st.tabs(["📋 Consultar", "➕ Novo setor"])

    with t2:
        with st.form("novo_setor", clear_on_submit=True):
            nome = st.text_input("Nome do setor *").strip()
            ok = st.form_submit_button("💾 Salvar setor", type="primary")
        if ok:
            if not nome:
                st.error("Informe o nome do setor.")
            elif existe(df, "setor", nome):
                st.error("⚠️ Esse setor já está cadastrado.")
            else:
                write("append", "Setores", rows=[dict(setor=nome)])
                flash("Setor cadastrado!")

    with t1:
        if df.empty:
            st.info("Nenhum setor cadastrado.")
            return
        acao, sel = tabela_acoes(df.sort_values("setor"), "set", "setor", acoes=("del",))
        if acao:
            with st.container(border=True):
                topo_painel(f"{ROTULOS['del']} — {sel}", "set")
                if (load("Atas")["setor"] == sel).any():
                    st.warning("Este setor está em uso por atas e não pode ser excluído.")
                elif st.checkbox("Confirmo a exclusão", key=f"setdel_{sel}") and \
                        st.button("🗑️ Excluir setor", type="primary"):
                    write("delete_where", "Setores", field="setor", value=sel)
                    concluir("set", "Setor excluído.")


# ----------------------------------------------------------------------------- USUÁRIOS (admin)
def page_usuarios():
    st.title("Usuários")
    df = load("Usuarios")
    n_admin = int((df["perfil"] == "admin").sum())
    t1, t2 = st.tabs(["📋 Consultar", "➕ Novo usuário"])

    with t2:
        with st.form("novo_user", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            u = c1.text_input("Usuário *").strip()
            s = c2.text_input("Senha *")
            perfil = c3.selectbox("Perfil", ["comum", "admin"])
            ok = st.form_submit_button("💾 Salvar usuário", type="primary")
        if ok:
            if not u or not s:
                st.error("Informe usuário e senha.")
            elif existe(df, "usuario", u):
                st.error("⚠️ Já existe um usuário com esse nome.")
            else:
                write("append", "Usuarios", rows=[dict(usuario=u, senha=s, perfil=perfil)])
                flash("Usuário cadastrado!")

    with t1:
        if df.empty:
            st.info("Nenhum usuário cadastrado.")
            return
        acao, sel = tabela_acoes(df[["usuario", "perfil"]], "usr", "usuario", acoes=("edit", "del"),
                                 filtros=("perfil",))
        if not acao:
            return
        row = df[df["usuario"] == sel].iloc[0]
        with st.container(border=True):
            topo_painel(f"{ROTULOS[acao]} — {sel}", "usr")
            if acao == "edit":
                with st.form(f"edit_user_{sel}"):
                    c1, c2 = st.columns(2)
                    s = c1.text_input("Senha *", row["senha"])
                    perfil = c2.selectbox("Perfil", ["comum", "admin"], index=1 if row["perfil"] == "admin" else 0)
                    ok = st.form_submit_button("💾 Salvar alterações", type="primary")
                if ok:
                    if not s:
                        st.error("A senha não pode ficar vazia.")
                    elif row["perfil"] == "admin" and perfil != "admin" and n_admin <= 1:
                        st.error("Deve existir ao menos um administrador.")
                    else:
                        write("replace_where", "Usuarios", field="usuario", value=sel,
                              rows=[dict(usuario=sel, senha=s, perfil=perfil)])
                        concluir("usr", "Usuário atualizado!")
            else:
                if sel == st.session_state.get("auth"):
                    st.warning("Você não pode excluir o próprio usuário.")
                elif row["perfil"] == "admin" and n_admin <= 1:
                    st.warning("Não é possível excluir o único administrador.")
                elif st.checkbox("Confirmo a exclusão", key=f"udelchk_{sel}") and \
                        st.button("🗑️ Excluir usuário", type="primary"):
                    write("delete_where", "Usuarios", field="usuario", value=sel)
                    concluir("usr", "Usuário excluído.")


# ----------------------------------------------------------------------------- main
def main():
    if not login():
        return
    paginas = {
        "Cadastros": [
            st.Page(page_atas, title="Atas de registro", icon=":material/description:", url_path="atas",
                    default=True),
            st.Page(page_empenhos, title="Notas de empenho", icon=":material/receipt_long:", url_path="empenhos"),
            st.Page(page_utilizados, title="Utilizações", icon=":material/inventory_2:", url_path="utilizacoes"),
        ],
    }
    if st.session_state.get("perfil") == "admin":
        paginas["Administração"] = [
            st.Page(page_setores, title="Setores", icon=":material/apartment:", url_path="setores"),
            st.Page(page_usuarios, title="Usuários", icon=":material/group:", url_path="usuarios"),
        ]
    pg = st.navigation(paginas, position="sidebar")

    with st.sidebar:
        st.divider()
        if st.session_state.get("perfil") == "admin" and st.secrets.get("PAINEL_URL"):
            st.link_button("Abrir painel de indicadores", st.secrets["PAINEL_URL"],
                           icon=":material/monitoring:", width="stretch")
        st.markdown(f":material/account_circle: **{st.session_state['auth']}**  \n"
                    f":gray[{st.session_state.get('perfil', 'comum')}]")
        if st.button("Atualizar dados", icon=":material/refresh:", width="stretch"):
            load.clear()
            st.rerun()
        if st.button("Sair", icon=":material/logout:", width="stretch"):
            st.session_state.clear()
            st.rerun()

    if msg := st.session_state.pop("flash", None):
        st.success(msg)
    try:
        pg.run()
    except (requests.RequestException, RuntimeError) as err:
        st.error(f"Falha ao comunicar com a planilha: {err}")


main()