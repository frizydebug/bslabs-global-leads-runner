"""Is this text a person's name? Used before a lead gets a named contact (owner, 30 Dec: named person first, company greeting if none).
The first word must be a known given name in the free multilingual name dictionary shipped with the gender-guesser package (used only
as a list of first names; nothing about gender is read or stored), and no word may be a common page word."""
import re, unicodedata
STOP = set("""
numero número identificacion identificación denominacion denominación social socia socio societat sociedad societa società limitada
datos actualizacion actualización comunidad propietarios propietario propietaria corporativa transparencia transparència galeria galería
contacto contactar contacto search home vai salta entrar utente continua contínua medicina legale business administracao administração
vantagens reservar online chalet montanha plazuela redes sociales aspectos financiamiento quienes quiénes somos hotel casa vacanze
pet friendly visa american express team equipe equipo seguros prodotti banca reale alto adige trentino madeira airport atlantic mirage
fundacion fundación junior achievement teléfonos telefonos principal partner fundador fundadora diretor diretora director directora
medica médica medico médico veterinaria veterinária veterinario veterinário fondatore fondatrice dottore dottoressa doctor doctora dentist
centro clinica clínica policlinico hospital studio dental dentista odontologia privacy cookie cookies politica política aviso legal
""".split())
_det = None

def _norm(w): return "".join(c for c in unicodedata.normalize("NFKD", w) if not unicodedata.combining(c)).lower()

def known_given(w):
    global _det
    try:
        if _det is None:
            import gender_guesser.detector as g; _det = g.Detector(case_sensitive=False)
        return _det.get_gender(w) != "unknown" or _det.get_gender(_norm(w)) != "unknown"
    except ImportError:
        return False   # without the dictionary nobody counts as named; the lead keeps the company greeting

def is_person_name(name):
    words = [w for w in re.split(r"\s+", name.strip()) if w]
    core = [w for w in words if w.lower() not in ("de", "da", "do", "dos", "das", "del", "di", "van", "von", "le", "la", "y", "e")]
    if not 2 <= len(core) <= 4: return False
    if any(_norm(w).strip(".,'’-") in STOP for w in core): return False
    if any(not re.fullmatch(r"[A-ZÀ-Ý][a-zà-ÿ'’-]+", w) for w in core): return False
    # 1 Jan test: "Peter Kornberg’s", "To Full-", "Warren Counties", "Ice Cream", "Barton Springs" passed; a real surname
    # doesn't end in 's / - and isn't a plain place or food word
    if re.search(r"(['’]s|-)$", core[-1]): return False
    if _norm(core[-1]) in {"springs", "counties", "county", "cream", "full", "park", "beach", "valley", "city", "street", "road",
                           "avenue", "lake", "hills", "heights", "village", "center", "centre", "square", "tours", "travel"}: return False
    return known_given(core[0])
