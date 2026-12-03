"""Register des LEDVANCE LHT-HV-…-F2 (baugleich Solis S6-EH3P, 3-phasiger HV-Hybrid, Protokoll „Hybrid Ver3.2“).

Alle Messwerte sind Input-Register (Funktionscode 04), Adressen wie im Solis-Protokoll (33000 = Modellnummer).
32-Bit-Werte: hohes Wort zuerst. Vorzeichen:
* 33263 Netzleistung am Zähler: positiv = Einspeisung, negativ = Bezug
* 33149 Akkuleistung: Betrag; Richtung in 33135 (0 = laden, 1 = entladen)

Quelle der Adressen: Solis-Protokoll, abgeglichen mit dem Projekt solis_modbus (Pho3niX90, MIT) und den Live-Werten
der Anlage.
"""

from __future__ import annotations

from dataclasses import dataclass

# Blöcke, die zyklisch gelesen werden (Start, Anzahl) – je höchstens 40 Register
BLOECKE = [(33022, 37), (33070, 27), (33116, 8), (33132, 26), (33161, 29), (33251, 36)]
# Optionale Blöcke: nicht jede Firmware/jedes BMS liefert sie; ein Modbus-Fehlercode schaltet sie ab
OPTIONAL = [(34348, 4)]
KENNUNG = (33000, 4)  # Modell, DSP-, HMI-, Protokollversion – einmal beim Start


@dataclass(frozen=True)
class Reg:
    addr: int
    typ: str = "u16"      # u16, s16, u32, s32
    faktor: float = 1.0


# Schlüssel → Register (nur die Rohwerte; abgeleitete Werte rechnet der Coordinator)
R: dict[str, Reg] = {
    # Kennung
    "modell": Reg(33000), "dsp": Reg(33001), "hmi": Reg(33002), "protokoll": Reg(33003),
    # Uhr
    "jahr": Reg(33022), "monat": Reg(33023), "tag": Reg(33024), "stunde": Reg(33025), "minute": Reg(33026),
    # PV
    "pv_gesamt_kwh": Reg(33029, "u32"), "pv_monat": Reg(33031, "u32"), "pv_vormonat": Reg(33033, "u32"),
    "pv_heute": Reg(33035, "u16", 0.1), "pv_gestern": Reg(33036, "u16", 0.1),
    "pv_jahr": Reg(33037, "u32"), "pv_vorjahr": Reg(33039, "u32"),
    "bms_temp": Reg(33043, "s16", 0.1),
    "pv_u1": Reg(33049, "u16", 0.1), "pv_i1": Reg(33050, "u16", 0.1),
    "pv_u2": Reg(33051, "u16", 0.1), "pv_i2": Reg(33052, "u16", 0.1),
    "pv_u3": Reg(33053, "u16", 0.1), "pv_i3": Reg(33054, "u16", 0.1),
    "pv_u4": Reg(33055, "u16", 0.1), "pv_i4": Reg(33056, "u16", 0.1),
    "pv_leistung": Reg(33057, "u32"),
    # Wechselrichter / Netzseite des WR
    "alarm": Reg(33070), "pv_bus_u": Reg(33071, "u16", 0.1),
    "u_l1": Reg(33073, "u16", 0.1), "u_l2": Reg(33074, "u16", 0.1), "u_l3": Reg(33075, "u16", 0.1),
    "i_l1": Reg(33076, "u16", 0.1), "i_l2": Reg(33077, "u16", 0.1), "i_l3": Reg(33078, "u16", 0.1),
    "wr_leistung": Reg(33079, "s32"),
    "wr_temp": Reg(33093, "s16", 0.1), "frequenz": Reg(33094, "u16", 0.01), "status": Reg(33095),
    # Fehler / Betrieb
    "fehler_netz": Reg(33116), "fehler_backup": Reg(33117), "fehler_akku": Reg(33118),
    "fehler_wr1": Reg(33119), "fehler_wr2": Reg(33120), "betrieb_bits": Reg(33121), "betriebsart": Reg(33122),
    # Akku
    "speicher_modus": Reg(33132),
    "akku_u": Reg(33133, "u16", 0.1), "akku_i": Reg(33134, "s16", 0.1), "akku_richtung": Reg(33135),
    "soc": Reg(33139), "soh": Reg(33140),
    "bms_u": Reg(33141, "u16", 0.01), "bms_i": Reg(33142, "s16", 0.1),
    "bms_ladegrenze": Reg(33143, "u16", 0.1), "bms_entladegrenze": Reg(33144, "u16", 0.1),
    "bms_fehler1": Reg(33145), "bms_fehler2": Reg(33146),
    # Zellwerte vom BMS (optional)
    "zelle_u_min": Reg(34348, "u16", 0.001), "zelle_u_max": Reg(34349, "u16", 0.001),
    "zelle_t_min": Reg(34350, "s16", 0.1), "zelle_t_max": Reg(34351, "s16", 0.1),
    "haus": Reg(33147), "backup_last": Reg(33148),
    "akku_p_betrag": Reg(33149, "s32"), "netzport_p": Reg(33151, "s32"),
    # Energie
    "akku_laden_gesamt_kwh": Reg(33161, "u32"), "akku_laden_heute": Reg(33163, "u16", 0.1),
    "akku_laden_gestern": Reg(33164, "u16", 0.1),
    "akku_entladen_gesamt_kwh": Reg(33165, "u32"), "akku_entladen_heute": Reg(33167, "u16", 0.1),
    "akku_entladen_gestern": Reg(33168, "u16", 0.1),
    "bezug_gesamt_kwh": Reg(33169, "u32"), "bezug_heute": Reg(33171, "u16", 0.1), "bezug_gestern": Reg(33172, "u16", 0.1),
    "einsp_gesamt_kwh": Reg(33173, "u32"), "einsp_heute": Reg(33175, "u16", 0.1), "einsp_gestern": Reg(33176, "u16", 0.1),
    "verbrauch_gesamt_kwh": Reg(33177, "u32"), "verbrauch_heute": Reg(33179, "u16", 0.1),
    "verbrauch_gestern": Reg(33180, "u16", 0.1),
    # Netzzähler (Smart Meter am Netzanschluss)
    "z_u_l1": Reg(33251, "u16", 0.1), "z_i_l1": Reg(33252, "u16", 0.01),
    "z_u_l2": Reg(33253, "u16", 0.1), "z_i_l2": Reg(33254, "u16", 0.01),
    "z_u_l3": Reg(33255, "u16", 0.1), "z_i_l3": Reg(33256, "u16", 0.01),
    "z_p_l1": Reg(33257, "s32"), "z_p_l2": Reg(33259, "s32"), "z_p_l3": Reg(33261, "s32"),
    "z_p": Reg(33263, "s32"),
    "z_pf": Reg(33281, "s16", 0.01), "z_frequenz": Reg(33282, "u16", 0.01),
    "z_bezug_gesamt": Reg(33283, "u32", 0.01), "z_einsp_gesamt": Reg(33285, "u32", 0.01),
}

STATUS = {
    0: "Normalbetrieb", 1: "Anlauf", 2: "Warten", 3: "Erzeugung", 4: "Bypass/Wechselrichten",
    5: "Bypass/Synchronisieren", 6: "Bypass/Netz", 7: "Bereitschaft", 8: "Leistungsreduktion", 10: "Selbsttest",
    12: "Parametrierung", 13: "Firmware-Update", 14: "Zeitgesteuertes Laden", 15: "Erzeugung",
    16: "Zeitgesteuertes Entladen", 4096: "Stopp", 4100: "Inselbetrieb (gesteuert)", 4117: "Kein Netz",
    4112: "Netz-Überspannung", 4113: "Netz-Unterspannung", 4114: "Netz-Überfrequenz", 4115: "Netz-Unterfrequenz",
    4146: "Übertemperatur", 4147: "Isolationsfehler", 4148: "Fehlerstrom",
}


def status_text(code: int | None) -> str | None:
    if code is None:
        return None
    return STATUS.get(code, f"Code 0x{code:04X}")


def dekodiere(regs: dict[int, int]) -> dict[str, float | int | None]:
    """Rohregister → Werte (fehlende Register → None)."""
    out: dict[str, float | int | None] = {}
    for key, r in R.items():
        lo = regs.get(r.addr)
        if lo is None:
            out[key] = None
            continue
        if r.typ in ("u32", "s32"):
            nxt = regs.get(r.addr + 1)
            if nxt is None:
                out[key] = None
                continue
            v = (lo << 16) | nxt
            if r.typ == "s32" and v & 0x80000000:
                v -= 1 << 32
        else:
            v = lo
            if r.typ == "s16" and v & 0x8000:
                v -= 1 << 16
        out[key] = round(v * r.faktor, 3) if r.faktor != 1 else v
    return out
