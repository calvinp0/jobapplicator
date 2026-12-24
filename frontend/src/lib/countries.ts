/**
 * The countries a posting's location text names. Boards write places in many
 * ways ("IL-Tel Aviv-MSO", "Melbourne, AUS; Remote - Canberra, Australia"),
 * so this reads names, codes and the cities boards give without a country.
 * One posting can be in several.
 */

// Country: other ways it is written, then cities that stand alone.
const PLACES: Record<string, string> = {
  Israel:
    "isr|tel[ -]?aviv|herzli?ya|haifa|jerusalem|ra'?anana|petah? tikva|yokneam|netanya|caesarea|kfar saba|ramat gan|rosh ha'?ayin|hod hasharon|be'?er sheva|rehovot|holon|bnei brak|tel hai|givatayim|ness ziona|rishon lezion|lod",
  Australia: "aus|sydney|melbourne|brisbane|perth|canberra|adelaide|queensland|new south wales",
  "United States":
    "usa|u\\.s\\.|new york|san francisco|seattle|boston|austin|chicago|los angeles|california|texas|massachusetts|washington",
  "United Kingdom": "uk|gbr|england|scotland|(?<!south )wales|london|edinburgh|manchester",
  Canada: "toronto|vancouver|montreal|ontario|quebec",
  Germany: "deu|berlin|munich|hamburg|frankfurt",
  France: "fra|paris",
  Netherlands: "nld|amsterdam|eindhoven|rotterdam",
  Ireland: "irl|dublin",
  Spain: "esp|madrid|barcelona",
  Portugal: "prt|lisbon|porto",
  Italy: "ita|milan|rome",
  Switzerland: "che|zurich|geneva|lausanne",
  Austria: "aut|vienna",
  Belgium: "bel|brussels",
  Sweden: "swe|stockholm",
  Denmark: "dnk|copenhagen",
  Norway: "oslo",
  Finland: "helsinki",
  Poland: "pol|warsaw|krakow|wroclaw",
  Czechia: "czech republic|prague",
  Romania: "bucharest",
  Hungary: "budapest",
  Greece: "athens",
  Ukraine: "kyiv|kiev|lviv",
  Serbia: "belgrade",
  Bulgaria: "sofia",
  Cyprus: "limassol|nicosia",
  Turkey: "türkiye|istanbul",
  "United Arab Emirates": "uae|dubai|abu dhabi",
  India: "ind|bangalore|bengaluru|hyderabad|pune|mumbai|delhi|chennai",
  Singapore: "sgp",
  Japan: "jpn|tokyo",
  China: "chn|shanghai|beijing|shenzhen",
  Taiwan: "twn|taipei|hsinchu",
  "South Korea": "kor|seoul",
  "New Zealand": "nzl|auckland|wellington",
  Brazil: "sao paulo|são paulo",
  Mexico: "mexico city",
  Argentina: "buenos aires",
  Vietnam: "hanoi|ho chi minh",
  Philippines: "manila",
  Malaysia: "kuala lumpur|penang",
  // Not countries, but all some remote postings say.
  "Anywhere in EMEA": "emea",
  "Anywhere in Europe": "europe",
  "Anywhere in APAC": "apac",
  "Anywhere in the Americas": "americas",
  Worldwide: "anywhere|global",
};

const PATTERNS = Object.entries(PLACES).map(
  ([country, also]) =>
    [country, new RegExp(`(?<![\\p{L}])(?:${country.toLowerCase()}|${also})(?![\\p{L}])`, "iu")] as const,
);

// Two-letter codes only where they stand for a country, in capitals:
// "IL-Tel Aviv", "Tel Aviv - IL". "Chicago, IL" is a state.
const CODES: Record<string, string> = { IL: "Israel", AU: "Australia", US: "United States", GB: "United Kingdom" };
const CODE = /^(IL|AU|US|GB)\s*-|\s-\s(IL|AU|US|GB)$/;

export const COUNTRY_UNKNOWN = "Country not given";

const isRegion = (name: string) => name === "Worldwide" || name.startsWith("Anywhere");

export function countriesOf(location: string | null | undefined): string[] {
  const found = new Set<string>();
  for (const part of (location ?? "").replace(/’/g, "'").split(";")) {
    const place = part.trim();
    const code = CODE.exec(place);
    if (code) found.add(CODES[code[1] ?? code[2]]);
    const named = PATTERNS.filter(([, pattern]) => pattern.test(place)).map(([name]) => name);
    // "Sydney, Australia, APAC" is in Australia, not anywhere in APAC.
    const countries = named.filter((name) => !isRegion(name));
    for (const name of countries.length || code ? countries : named) found.add(name);
  }
  return found.size ? [...found] : [COUNTRY_UNKNOWN];
}
