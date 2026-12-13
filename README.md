# Car Deals – oferte de mașini electrice în Home Assistant

Add-on care caută anunțuri pe site-urile alese de tine, aplică filtrele tale și îți trimite un raport cu ofertele bune
(notificare pe telefon + senzor `sensor.car_deals_count` + panou „Oferte mașini” în bara laterală).

## Rulare orară și notificări

* **Rulare:** `run_every_hours: 1` face căutarea în fiecare oră fixă (00:00, 01:00, ...). `2` = din două în două ore, `0` = folosește
  orele fixe din `run_times`. Se poate schimba și din panou.
* **Notificare doar pentru ce e nou:** cu `notify_only_new: true` (implicit) primești mesaj doar pentru anunțurile pe care nu ți le-am
  mai trimis sau al căror preț a scăzut de la ultima notificare. Dacă nu apare nimic nou, nu primești nimic. Dacă trimiterea
  eșuează, anunțurile nu sunt marcate ca trimise și se reîncearcă la rularea următoare. Cu `false` primești lista completă
  de fiecare dată.
* **Telefon:** în `notify_service` (sau în panou) pui `notify.mobile_app_<telefonul_tau>`; butonul „Trimite o notificare de test"
  din panou verifică imediat dacă ajunge. Notificarea deschide primul anunț la apăsare și o înlocuiește pe cea veche (același `tag`).
* Politețe: la o căutare pe oră, add-on-ul face cel mult `max_pages_per_search` cereri pe sursă, cu pauză între ele.

## Scutere cu benzină (ex: Yamaha/Honda 125 cmc, sub 3.000 lei, din Cluj/Timiș/Sălaj)

Tab-ul **Scutere** din panou are: marci, **preț maxim în lei** (anunțurile în euro sunt convertite cu `ron_per_eur`),
**cilindree minimă/maximă** (cmc), **județe/localități** și bifa **Doar electrice**. Debifată, nu se mai cere autonomie și nu
se mai respinge „benzină/termic". Valori pentru exemplul de mai sus: `scooter_brands: [Yamaha, Honda]`,
`scooter_max_price_ron: 3000`, `scooter_min_cc: 125`, `scooter_max_cc: 125`,
`scooter_locations: [Salaj, Cluj, Timis]`, `scooter_electric_only: false`, `scooter_max_listing_age_days: 4`.

* **Locația** se caută în textul anunțului. Pentru Cluj, Timiș și Sălaj sunt incluse și localitățile mari (Zalău, Lugoj,
  Timișoara, Dej, Turda etc.), pentru că multe site-uri arată doar orașul. Un sat care nu e în listă poate fi ratat: pune-l în câmpul de
  locații sau folosește și filtrul de județ al site-ului în linkul sursei.
* **Cilindreea** se citește din titlu („125 cc", „SH 125i", „NMAX 155"). Dacă lipsește, anunțul rămâne cu avertismentul
  „cilindree necunoscută: verific-o".
* Dacă sursa nu e doar de scutere (ex: motociclete), pot apărea și modele precum MT-125; folosește linkuri din categoria scutere.

## Mașini, scutere și mai multe site-uri

Fiecare **sursă de căutare** are un tip: **Mașină** sau **Scuter**. Tipul alege setul de filtre aplicat anunțurilor din
sursa respectivă (preț, autonomie, an, vechime, mărci, cuvinte excluse), deci mașinile și scuterele au praguri separate.
Valori implicite pentru scutere: până la 3.000 €, autonomie peste 50 km, din 2022 (le schimbi din panou). Trotinetele
și bicicletele sunt excluse implicit prin cuvinte cheie.

Poți adăuga oricâte surse, de pe orice site: lipești linkul unei căutări cu filtrele aplicate pe site. Add-on-ul citește
întâi JSON-ul încorporat în pagină (Autovit, OLX, AutoScout24), iar dacă nu găsește nimic, citește cardurile HTML
(titlu, link, preț, an, km, data „Azi / Ieri / 12 decembrie”). Sursele sugerate din panou sunt puncte de plecare: verifică-le
cu „Testează un link". Site-urile care încarcă lista doar prin JavaScript nu pot fi citite.

Autonomia scuterelor se citește din anunț sau se estimează din model (tabel prudent în `app/ranges.py`, suprascriibil cu
`range_overrides`, ex: `niu=70`).

## Setări din panou (cel mai simplu)

Deschide panoul **Oferte mașini** din bara laterală și extinde secțiunea **Setări**. Acolo alegi:
mărcile care te interesează (butoane bifabile + câmp pentru orice altă marcă), prețul, autonomia, anul, vechimea
anunțului, kilometrajul, orele de rulare, cuvintele cerute/excluse și linkurile de căutare (unul pe linie, opțional
`Nume | link`). Se salvează și se aplică imediat, fără repornire. Valorile din panou au prioritate față de pagina de
configurare; butonul „Revino la configurarea add-on-ului" le șterge.

Filtrul de mărci caută marca la începutul unui cuvânt din titlul anunțului (`mg` prinde `MG4` și `MG ZS`, dar nu `Smart`;
`vw` și `volkswagen` sunt echivalente). Lista goală înseamnă toate mărcile. Notificarea pe telefon
(`notify_service`) și opțiunile rare rămân în pagina de configurare a add-on-ului.

## Configurare din pagina add-on-ului (Setări → Add-on-uri → Car Deals → Configurare)

| Opțiune | Ce face |
|---|---|
| `searches` | **Ce și unde cauți.** Intri pe Autovit / OLX / AutoScout24, pui filtrele (electric, preț, an), sortezi „cele mai noi” și **copiezi linkul din bara browserului** aici. Poți adăuga oricâte căutări, pe orice site. |
| `run_times` | **Când rulează**, ora locală din Home Assistant. Ex: `08:00` și `18:00`. |
| `brands` | Mărcile dorite (ex: `BYD`, `MG`); gol = toate. |
| `max_price_eur` | Preț maxim în euro (anunțurile în lei sunt convertite cu `ron_per_eur`). |
| `min_range_km` | Autonomie minimă. |
| `min_year` | Anul minim de fabricație (pentru „max 2 ani” în dec. 2026: `2024`; anii egali cu limita sunt marcați „verifică luna înmatriculării”). |
| `max_listing_age_days` | Vechimea maximă a anunțului (ex: `4`). |
| `max_km` | Kilometraj maxim (`0` = fără limită). |
| `include_unknown_range` | `true` = păstrează și anunțurile unde autonomia nu poate fi aflată (marcate „verific-o”). |
| `include_keywords` / `exclude_keywords` | Cuvinte care trebuie / nu au voie să apară în titlu sau descriere. |
| `range_overrides` | Corectezi autonomia unui model: `mg4=350`. |
| `notify_service` | Ex: `notify.mobile_app_telefonul_tau` (îl găsești în Unelte dezvoltator → Acțiuni). Gol = fără notificare. |
| `notify_when_empty` | Trimite notificare și când nu e nicio ofertă. |
| `run_on_start` | Rulează o dată și la pornirea add-on-ului. |

După ce salvezi configurarea, repornește add-on-ul.

## Cum alege „ofertele bune”

* Anunțurile trec prin filtre (preț, an, km, autonomie, vechime, cuvinte cheie, doar electrice).
* Cele rămase sunt ordonate după scor: cât de **sub prețul pieței** sunt (față de mediana aceluiași model din rezultate, dacă
  sunt cel puțin 3 anunțuri), autonomie, kilometraj, dacă sunt **noi** sau dacă au **scăzut de preț** de la rularea anterioară.
* **Autonomia**: se citește din anunț când e scrisă; altfel se estimează din model (tabel în `app/ranges.py`, valori WLTP
  minime des întâlnite) și apare cu `*`. Verific-o mereu în fișa tehnică.
* **Vechimea anunțului**: se folosește data publicării când o oferă site-ul; altfel, ziua în care add-on-ul l-a văzut prima dată
  (la prima rulare, toate anunțurile contează ca „văzute azi”).

## Date expuse în Home Assistant

* `sensor.car_deals_count` – numărul de oferte; atribute: `new`, `last_run`, `deals` (primele 10).
* Eveniment `car_deals_report` – la fiecare rulare (poți construi automatizări pe el).

## Dacă un site nu returnează nimic

Add-on-ul citește JSON-ul pe care site-urile îl încorporează în pagină, nu selectori CSS. Dacă un site își schimbă
structura sau blochează cererile automate, în panou apare un mesaj la căutarea respectivă. Folosește secțiunea
**„Testează un link de cautare”** din panou: arată câte anunțuri a citit și salvează pagina în `/data/debug/last.html`,
ca să se poată ajusta parserul.

## Dezvoltare

```
cd car_deals
python3 -m unittest discover -s tests -t .
```
Doar biblioteca standard Python, fără dependențe externe.
