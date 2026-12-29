import { useSyncExternalStore } from "react";

/**
 * Straight-line distance from the user's town to a posting's. Worked out in
 * the browser from the table below: the home town is kept in this browser and
 * sent nowhere.
 */

// Town | other ways boards write it (Hebrew too): latitude, longitude. Written
// without apostrophes and with spaces for hyphens, as `plain` leaves a text.
const TABLE: Record<string, [number, number]> = {
  "Tel Aviv|tel aviv yafo|telaviv|yafo|jaffa|תל אביב|תל אביב יפו|יפו": [32.08, 34.78],
  "Jerusalem|ירושלים": [31.78, 35.22],
  "Haifa|חיפה": [32.8, 34.99],
  "Rishon LeZion|rishon le zion|rishon letzion|rishon leziyyon|ראשון לציון": [31.96, 34.8],
  "Petah Tikva|petach tikva|petah tiqwa|petach tiqva|petah tiqva|פתח תקווה|פתח תקוה": [32.09, 34.89],
  "Ashdod|אשדוד": [31.8, 34.65],
  "Netanya|נתניה": [32.33, 34.86],
  "Beer Sheva|beersheba|beersheva|be er sheva|באר שבע": [31.25, 34.79],
  "Holon|חולון": [32.01, 34.78],
  "Bnei Brak|bene beraq|bne brak|בני ברק": [32.08, 34.83],
  "Ramat Gan|רמת גן": [32.07, 34.82],
  "Givatayim|givataim|גבעתיים": [32.07, 34.81],
  "Bat Yam|בת ים": [32.02, 34.75],
  "Ashkelon|אשקלון": [31.67, 34.57],
  "Rehovot|rehovoth|רחובות": [31.89, 34.81],
  "Herzliya|herzliyya|herzlia|herzeliya|hertzliya|הרצליה": [32.16, 34.84],
  "Kfar Saba|kefar sava|כפר סבא": [32.18, 34.91],
  "Raanana|ra anana|רעננה": [32.18, 34.87],
  "Hod HaSharon|hod ha sharon|הוד השרון": [32.15, 34.89],
  "Ramat HaSharon|ramat ha sharon|רמת השרון": [32.15, 34.84],
  "Rosh HaAyin|rosh haayin|rosh ha ayin|ראש העין": [32.1, 34.96],
  "Modiin|modiin maccabim reut|modi in|מודיעין|מודיעין מכבים רעות": [31.9, 35.01],
  "Lod|לוד": [31.95, 34.89],
  "Ramla|ramle|רמלה": [31.93, 34.87],
  "Ness Ziona|nes ziona|nes tziona|ness tziona|נס ציונה": [31.93, 34.8],
  "Yavne|יבנה": [31.88, 34.74],
  "Or Yehuda|אור יהודה": [32.03, 34.85],
  "Yehud|יהוד": [32.03, 34.89],
  "Kiryat Ono|קרית אונו|קריית אונו": [32.06, 34.86],
  "Airport City|איירפורט סיטי": [31.99, 34.9],
  "Ben Gurion Airport|נתבג": [32.0, 34.88],
  "Shoham|שוהם": [32.0, 34.95],
  "Hadera|חדרה": [32.44, 34.92],
  "Caesarea|qesarya|קיסריה": [32.5, 34.9],
  "Or Akiva|אור עקיבא": [32.51, 34.92],
  "Zichron Yaakov|zikhron yaakov|זכרון יעקב": [32.57, 34.95],
  "Yokneam|yokneam illit|yoqneam|yoqneam illit|yokneam ilit|yoqneam ilit|יקנעם|יקנעם עילית|יוקנעם": [32.66, 35.1],
  "Nesher|נשר": [32.77, 35.04],
  "Tirat Carmel|tirat hacarmel|טירת כרמל|טירת הכרמל": [32.76, 34.97],
  "Kiryat Ata|קרית אתא|קריית אתא": [32.81, 35.11],
  "Kiryat Bialik|קרית ביאליק|קריית ביאליק": [32.83, 35.09],
  "Kiryat Motzkin|קרית מוצקין|קריית מוצקין": [32.84, 35.08],
  "Kiryat Yam|קרית ים|קריית ים": [32.85, 35.07],
  "Acre|akko|עכו": [32.93, 35.08],
  "Nahariya|naharia|נהריה": [33.01, 35.1],
  "Karmiel|carmiel|כרמיאל": [32.92, 35.3],
  "Misgav|משגב": [32.86, 35.27],
  "Tefen|migdal tefen|תפן": [33.0, 35.28],
  "Maalot|maalot tarshiha|מעלות|מעלות תרשיחא": [33.02, 35.27],
  "Nazareth|נצרת": [32.7, 35.3],
  "Nof HaGalil|nazareth illit|נוף הגליל": [32.71, 35.33],
  "Migdal HaEmek|migdal ha emek|migdal haemeq|מגדל העמק": [32.68, 35.24],
  "Afula|עפולה": [32.61, 35.29],
  "Tiberias|teverya|טבריה": [32.79, 35.53],
  "Safed|tzfat|zefat|צפת": [32.96, 35.5],
  "Rosh Pina|rosh pinna|ראש פינה": [32.97, 35.54],
  "Kiryat Shmona|קרית שמונה|קריית שמונה": [33.21, 35.57],
  "Tel Hai|תל חי": [33.24, 35.58],
  "Katzrin|קצרין": [32.99, 35.69],
  "Beit Shean|בית שאן": [32.5, 35.5],
  "Shefa Amr|shfaram|שפרעם": [32.81, 35.17],
  "Umm al Fahm|אום אל פחם": [32.52, 35.15],
  "Pardes Hanna|pardes hanna karkur|פרדס חנה|פרדס חנה כרכור": [32.47, 34.97],
  "Even Yehuda|אבן יהודה": [32.27, 34.89],
  "Kadima|kadima zoran|קדימה|קדימה צורן": [32.28, 34.92],
  "Tel Mond|תל מונד": [32.25, 34.92],
  "Tira|טירה": [32.23, 34.95],
  "Kfar Yona|כפר יונה": [32.32, 34.93],
  "Ariel|אריאל": [32.1, 35.17],
  "Beit Shemesh|bet shemesh|בית שמש": [31.75, 34.99],
  "Beitar Illit|beitar ilit|betar illit|ביתר עילית": [31.7, 35.12],
  "Shefayim|שפיים": [32.22, 34.82],
  "Mevaseret Zion|מבשרת ציון": [31.8, 35.15],
  "Maale Adumim|מעלה אדומים": [31.78, 35.3],
  "Gedera|גדרה": [31.81, 34.78],
  "Gan Yavne|גן יבנה": [31.79, 34.71],
  "Kiryat Malakhi|kiryat malachi|קרית מלאכי|קריית מלאכי": [31.73, 34.75],
  "Kiryat Gat|qiryat gat|קרית גת|קריית גת": [31.61, 34.77],
  "Sderot|שדרות": [31.53, 34.6],
  "Netivot|נתיבות": [31.42, 34.59],
  "Ofakim|אופקים": [31.31, 34.62],
  "Omer|עומר": [31.27, 34.85],
  "Dimona|דימונה": [31.07, 35.03],
  "Yeruham|yerucham|ירוחם": [30.99, 34.93],
  "Arad|ערד": [31.26, 35.21],
  "Mitzpe Ramon|מצפה רמון": [30.61, 34.8],
  "Eilat|אילת": [29.56, 34.95],
};

const plain = (text: string) =>
  text
    .toLowerCase()
    .replace(/['’‘`׳״"]/g, "")
    .replace(/[\s\-–—־_.]+/g, " ")
    .trim();

interface Town {
  name: string;
  at: [number, number];
}

const BY_NAME = new Map<string, Town>();
for (const [names, at] of Object.entries(TABLE)) {
  const [name] = names.split("|");
  for (const written of names.split("|")) BY_NAME.set(plain(written), { name, at });
}
export const TOWN_NAMES = Object.keys(TABLE)
  .map((names) => names.split("|")[0])
  .sort();

// Longest first, so "Kiryat Gat" is not read as something shorter.
const NAMES = [...BY_NAME.keys()].sort((a, b) => b.length - a.length).join("|");
const TOWN = () => new RegExp(`(?<![\\p{L}])(?:${NAMES})(?![\\p{L}])`, "gu");
// "Herzliya, Tel Aviv District" is in Herzliya; "Haifa District" is no town.
const AREA = new RegExp(`(?<![\\p{L}])(?:מחוז (?:${NAMES})|(?:${NAMES}) (?:district|area|region|metropolitan))(?![\\p{L}])`, "gu");

export function townNamed(text: string): string | null {
  return BY_NAME.get(plain(text))?.name ?? null;
}

// Small enough to measure from its city; the other districts are not.
const TEL_AVIV_AREA = /(?<!\p{L})(?:tel aviv (?:yafo )?(?:district|area|region|metropolitan)|מחוז תל אביב)(?!\p{L})/u;

/** The towns a posting's location names: one per place, or all of a list. */
function townsIn(location: string | null | undefined): Town[] {
  const text = location ?? "";
  const list = /^\s*\d+ locations/i.test(text);
  return text.split(/[;/|\n]/).flatMap((place) => {
    const words = plain(place);
    const found = [...words.replace(AREA, " ").matchAll(TOWN())].map((m) => BY_NAME.get(m[0]) as Town);
    // Boards add the nearest city: "Caesarea, Haifa, Israel" is in Caesarea.
    if (!found.length && TEL_AVIV_AREA.test(words)) return [BY_NAME.get("tel aviv") as Town];
    return list ? found : found.slice(0, 1);
  });
}

function between([lat1, lon1]: [number, number], [lat2, lon2]: [number, number]): number {
  const rad = Math.PI / 180;
  const h =
    Math.sin(((lat2 - lat1) * rad) / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

/** Whole km to the nearest town the location names; null when that is unknown. */
export function kmBetween(home: string | null, location: string | null | undefined): number | null {
  const from = home ? BY_NAME.get(plain(home)) : undefined;
  if (!from) return null;
  const towns = townsIn(location);
  return towns.length ? Math.round(Math.min(...towns.map((town) => between(from.at, town.at)))) : null;
}

/** " · 32 km away", or nothing when it is unknown. */
export function distanceNote(home: string | null, location: string | null | undefined): string {
  const km = kmBetween(home, location);
  if (km === null) return "";
  return km === 0 ? " · in your town" : ` · ${km} km away`;
}

const KEY = "jobapply.home-town";
const listeners = new Set<() => void>();

function readHome(): string | null {
  try {
    return townNamed(localStorage.getItem(KEY) ?? "");
  } catch {
    return null;
  }
}

export function setHomeTown(town: string | null) {
  try {
    if (town) localStorage.setItem(KEY, town);
    else localStorage.removeItem(KEY);
  } catch {
    // Storage is off in this browser: there is no distance then.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export const useHomeTown = () => useSyncExternalStore(subscribe, readHome);
