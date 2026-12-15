# LEDVANCE Energie – Wechselrichter & Speicher in Home Assistant

Eigene Home-Assistant-Integration für den Hybrid-Wechselrichter **LEDVANCE LHT-HV-…-F2** (z. B. LHT-HV-10K F2-DC-WIBE-METER-EU) mit HV-Speicher **LES-HV** (Module LES-HV-4K, BMS LES-HV-SYS). Der LEDVANCE-Wechselrichter ist baugleich mit dem **Solis S6-EH3P** und spricht dessen Modbus-Protokoll. Andere Solis-Hybridgeräte mit demselben Registersatz sollten deshalb auch funktionieren.

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tobiwillmann90-stack&repository=Ledvance-Wechselrichter&category=integration)

## Was sie kann

- **Eigene Modbus-Verbindung**, auswählbar bei der Einrichtung:
  - **Netzwerk**: Modbus-Gateway (z. B. Waveshare RS485-zu-Ethernet) oder Modbus-Proxy, wahlweise *Modbus TCP* oder *Modbus RTU über TCP* (transparenter Modus).
  - **USB-RS485-Stick** direkt am Home-Assistant-Rechner (`/dev/serial/by-id/…`, `/dev/ttyUSB0`), ohne Zusatzpakete.
  - Die Verbindung lässt sich später über *Neu konfigurieren* ändern.
- **Dashboard „PV-Anlage“** in der Seitenleiste, mit einer interaktiven Energiefluss-Grafik:
  - PV, Netz, Haus, Wärmepumpe und Speichertürme mit animierten Flüssen. Laufrichtung und Tempo folgen der Leistung.
  - Die Speichertürme zeigen den gemeinsamen Ladezustand, dazu die Restzeit bis leer oder voll.
  - Darunter stehen die Tageswerte: PV, Verbrauch, Bezug, Einspeisung, Autarkie und Eigenverbrauch.
  - Jedes Element öffnet beim Antippen den Verlauf.
  - Weitere Seiten: Speicher (BMS), Photovoltaik (Strings), Netz & Verbrauch (Phasen), Wechselrichter.
- **Wärmepumpe als eigener Zweig**: Einen beliebigen Leistungssensor auswählen, z. B. `sensor.wp_leistung_elektrisch` aus der [Avarma-Integration](https://github.com/tobiwillmann90-stack/Avarma-Control-Seriell). Daraus entsteht zusätzlich „Hausverbrauch ohne Wärmepumpe“.
- **Zähler für das Home-Assistant-Energie-Dashboard**: PV-Erzeugung, Netzbezug, Einspeisung, Akku geladen und entladen sowie Verbrauch.
  - Sie werden mit 0,1 kWh Auflösung aus den Tageswerten des Wechselrichters fortgeschrieben, nicht nur in ganzen kWh.
  - Sie laufen nie rückwärts und überstehen Neustarts.
- **Speicher steuern** (optional, standardmäßig aus): Speicher sperren und gezielt günstigen Strom aus dem Netz einkaufen. Details im Abschnitt unten.
- Ohne eingeschaltete Speichersteuerung schreibt die Integration nichts in den Wechselrichter.

## Installation

1. HACS → ⋮ → *Benutzerdefinierte Repositories* → `https://github.com/tobiwillmann90-stack/Ledvance-Wechselrichter`, Typ *Integration*. Alternativ den Button oben nutzen.
2. „LEDVANCE Energie“ herunterladen und Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → LEDVANCE Energie*, dann die Verbindungsart wählen:
   - **Netzwerk**: IP des Gateways oder Proxys, Port (meist 502) und Slave-ID (Standard 1). Protokoll *Modbus TCP*, wenn das Gateway Modbus TCP ↔ RTU umsetzt. *RTU über TCP*, wenn es die Daten nur durchreicht.
   - **USB-Stick**: Schnittstelle, Baudrate 9600, Slave-ID.

### Umstieg von Solis-Modbus

Auf dem RS485-Bus darf immer nur **ein** Master fragen. Wenn beide Integrationen eine Zeit lang parallel laufen sollen, um die Werte zu vergleichen, verbinden sich beide mit dem **Modbus-Proxy** statt direkt mit dem Waveshare. Danach Solis-Modbus entfernen. Den Proxy kann man dann behalten oder die Integration direkt auf den Waveshare umstellen.

## Einstellungen (Integration → Konfigurieren)

| Einstellung | Standard | Bedeutung |
|---|---|---|
| Speicherkapazität | 49,2 kWh | alle Türme zusammen (3 × 4 × LES-HV-4K à 4,096 kWh) |
| Anzahl Türme | 3 | verbaute Türme |
| Aktive Türme | 0 = automatisch | sonst feste Anzahl, falls die Erkennung nicht passt |
| Entladegrenze | 10 % | wie am Wechselrichter eingestellt; für „nutzbar“ und Restzeit |
| Wärmepumpe | `sensor.wp_leistung_elektrisch`, falls vorhanden | Leistungssensor (W oder kW) |
| Dashboard | an | Dashboard „PV-Anlage“ in der Seitenleiste |

## Speicher steuern (Strom einkaufen)

Einschalten unter Integration → Konfigurieren → **Speichersteuerung erlauben**. Danach steht im Dashboard „PV-Anlage“ auf der Seite **Steuerung**:

- **Speicher gesperrt**: Der Akku entlädt nicht. PV-Überschuss lädt ihn weiter. Antippen sperrt oder gibt frei.
- **Speicher entladen bis** (0 = aus): Der Akku entlädt nur bis zu diesem Ladestand, z. B. 50 %, und hält ihn dann. PV-Überschuss lädt weiter.
  - Liegt der Akku beim Einschalten schon darunter, hält er den aktuellen Stand. Lädt PV nach, wird die Grenze bis genau zum eingestellten Wert mitgezogen.
  - Der Reserve-SOC liegt nie über dem Ladestand, damit der Wechselrichter nicht aus dem Netz nachlädt.
  - Das lässt sich mit „Speicher gesperrt“ und dem Ladeplan kombinieren. Es gilt jeweils die höhere Grenze.
- **Strom einkaufen**: Menge in kWh, Zeitfenster von–bis und Ladeleistung eintragen, dann **Laden planen** antippen.
  - Im Zeitfenster lädt der Wechselrichter mit der eingestellten Leistung, bis die Menge erreicht oder das Fenster vorbei ist.
  - Liegt das Fenster heute schon zurück, gilt es für morgen. Fenster über Mitternacht (z. B. 22:00–05:00) gehen auch.
  - Nach dem Laden wird der Speicher **automatisch gesperrt**, damit die gekaufte Energie erhalten bleibt, bis man ihn freigibt.

So funktioniert es im Wechselrichter:

- **Laden** nutzt den Fernsteuerbefehl „Zwangsladen“ (43135/43136) mit Zeitablauf (43282 = 5 min). Home Assistant erneuert ihn jede Minute. Fällt Home Assistant oder die Verbindung aus, kehrt der Wechselrichter spätestens nach 5 Minuten von selbst zum Normalbetrieb zurück.
- **Sperren** nutzt den **Battery-Reserve-Modus**. Am LHT-HV-10K F2 getestet:
  1. Bit 4 in 43110 setzen. Ohne dieses Bit lassen sich die nächsten beiden Register nicht schreiben.
  2. Netzladeleistung im Reserve-Modus (43394) auf das Minimum von **300 W** setzen. Weniger lässt der Wechselrichter nicht zu. So lädt er höchstens langsam nach, falls der Ladestand knapp unter den Reserve-SOC rutscht.
  3. Reserve-SOC (43024) auf den aktuellen Ladestand setzen.
  - Lädt PV nach, wird der Reserve-SOC in 5-%-Schritten nachgezogen. Werte, die in der App verstellt werden, setzt die Integration jede Minute zurück.
  - **Freigeben:** erst die Netzladeleistung zurück, dann das Bit aus. Das Bit wird immer gelöscht. Der Reserve-SOC bleibt auf dem Sperrwert. Läge er beim nächsten Einschalten über dem Ladestand, würde der Wechselrichter sofort mit voller Leistung aus dem Netz laden.
  - **Rückfall:** Übernimmt der Wechselrichter die Netzladeleistung nicht, wird der Reserve-Modus sofort zurückgenommen. Gesperrt wird dann über die Entlade-SOC (43011). Die nimmt höchstens 40 % an, Werte darüber verwirft der Wechselrichter ohne Fehlermeldung. Am Schalter erscheint dann eine Warnung.
  - Die Sperre bleibt über Neustarts bestehen.
- Schaltet man die Speichersteuerung aus, werden Sperre und Laden zurückgenommen.
- Lädt der Akku während eines Plans über mehrere Minuten deutlich weniger als eingestellt, zeigt der Ladeplan eine Warnung („Wechselrichter lädt nur … W“).
  - Beobachtet am LHT-HV-10K F2: Hat der Akku die Entlade-SOC erreicht, lädt der Wechselrichter von sich aus langsam aus dem Netz nach (ca. 200–300 W), bis etwa Entlade-SOC + 10 %.
  - Solange dieses Erholungsladen läuft, nimmt er den Zwangsladebefehl zwar an, setzt ihn aber nicht um.
- Die betroffenen Einstellungen des Wechselrichters sind als Diagnose-Sensoren sichtbar („WR …“).

## Laden unter der Entladegrenze (Erholungsladen)

Liegt der Ladestand unter der Entladegrenze, ignoriert der LHT-HV-10K F2 den Ladebefehl und auch das Netzladen der Reserve. Er lädt dann nur mit seiner eigenen Zwangsladung, deren Leistung die „Maximale Netzleistung beim Zwangsaufladen“ (Register 43027) begrenzt – getestet: 1000 W → ~950 W, 10 kW → 9,7 kW. Steht sie still, stößt das Einschalten von Peak-Shaving sie an.

Deshalb gilt seit 0.6.0:

- Während eines Ladeplans steht 43027 auf der Plan-Leistung. Greift der Ladebefehl nicht (unter der Entladegrenze oder nach 2 min deutlich zu wenig), schaltet die Integration zusätzlich Peak-Shaving ein und stößt es bei Bedarf neu an.
- Ohne Ladeplan steht 43027 auf **500 W**; selbst eingeschaltetes Peak-Shaving wird wieder ausgeschaltet.
- Der Reserve-SOC wird nie unter die Entladegrenze gesetzt (das verwirft der Wechselrichter).

## Steuerung pausieren und Battery-Reserve direkt

- **Steuerung pausiert**: Die Integration schreibt nichts mehr, in der App eingestellte Werte bleiben. Beim Pausieren beendet sie nur ihr eigenes Laden (Ladebefehl aus, eigenes Peak-Shaving aus, Zwangsladung 500 W). Sperre, „Entladen bis“ und Ladepläne wirken erst wieder nach dem Fortsetzen.
- **WR Batterie-Reserve** (Schalter) und **WR Batterie-Reserve SOC** (Schieberegler) stellen die Battery-Reserve direkt im Wechselrichter ein. Bedienbar, wenn „Speicher gesperrt“ und „Entladen bis“ aus sind oder die Steuerung pausiert ist – sonst würde die Steuerung sie zurücksetzen. Liegt der Reserve-SOC über dem Ladestand, lädt der Wechselrichter mit der Netzladeleistung der Reserve aus dem Netz nach.

## Batterie heilen

**WR Batterie heilen** (Schalter, 43110 Bit 10) und **WR Batterie Heilung SOC** (Schieberegler, 43482) entsprechen „Schalter zum Heilen der Batterie“ und „Batterie Heilung SOC“ in der App: Der Wechselrichter lädt langsam bis zum eingestellten Ladestand, damit sich Türme und Zellen angleichen. Die Steuerung verändert beides nicht.

## Zu- und abgeschaltete Türme

Der Ladezustand vom BMS bezieht sich nur auf die eingeschalteten Türme. Damit Inhalt, „nutzbar“ und Restzeit stimmen, erkennt die Integration die Zahl der aktiven Türme selbst:

- Das BMS meldet als Strombegrenzung die Summe aller aktiven Türme, je Turm 40 A laut Datenblatt.
- Gezählt wird der höchste Wert von Lade- und Entladegrenze der letzten Stunde, weil das BMS bei Kälte oder fast vollem bzw. leerem Speicher drosselt.
- Ein zugeschalteter Turm wird sofort erkannt, ein abgeschalteter nach spätestens einer Stunde.
- Gerechnet wird mit Speicherkapazität × aktive Türme / verbaute Türme.
- In der Grafik werden inaktive Türme ausgegraut.

## Vorzeichen

| Sensor | positiv | negativ |
|---|---|---|
| Netzleistung | Bezug | Einspeisung |
| Akkuleistung | Laden | Entladen |
| Netz L1–L3 Leistung (Zähler-Rohwerte) | Einspeisung | Bezug |

Für Netz und Akku gibt es zusätzlich getrennte, immer positive Sensoren: Netzbezug, Einspeisung, Akku Lade- und Entladeleistung.

## Eingebautes Energie-Dashboard von Home Assistant

*Einstellungen → Dashboards → Energie*:

- **Netz**: Bezug `Energie Netzbezug gesamt`, Einspeisung `Energie Einspeisung gesamt`
- **Solar**: `Energie PV Erzeugung gesamt`
- **Batterie**: hinein `Energie Akku geladen gesamt`, heraus `Energie Akku entladen gesamt`
- **Einzelgerät** (optional): den Energiezähler der Wärmepumpe

## Danke

- Die Registerbelegung stammt aus der Solis-Protokollbeschreibung (RS485 MODBUS Hybrid Inverter, „Protocol 32“).
- Gegengeprüft wurde sie mit dem Projekt [solis_modbus](https://github.com/Pho3niX90/solis_modbus) von Pho3niX90 (MIT-Lizenz).
- Die Integration ist eigenständig geschrieben und enthält keinen Code aus diesem Projekt.

LEDVANCE und Solis sind Marken ihrer jeweiligen Inhaber. Dies ist kein offizielles Produkt.

## Lizenz

MIT
