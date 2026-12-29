/**
 * What kind of work a job is, and its level, read from its title by fixed
 * rules. A title can name more than one kind ("Solutions Architect - DevOps").
 */

const PRODUCT = "Product & project management";
const word = (source: string) => new RegExp(`(?<![\\p{L}\\d])(?:${source})(?![\\p{L}\\d])`, "iu");

// Jobs around the engineering, by what they are called. Read first: "Account
// Executive, AI" sells AI, it does not build it.
const BUSINESS: [string, RegExp][] = [
  [
    PRODUCT,
    word(
      "product (?:marketing )?(?:manager|management|owner|lead|line|director|operations)|(?:head|vp|director|manager)(?: of|,)? product|chief product.*|product managers?|(?:project|program|programme|delivery|release|npi)(?: \\p{L}+)? (?:manager|management|coordinator|lead|director)|scrum master|tpm|pmo|מנהל(?:/?ת|\\.ת)? (?:מוצר|פרויקט(?:ים)?)",
    ),
  ],
  [
    "Sales & marketing",
    word(
      "account (?:executive|director|associate|representative|management|manager)|(?:sales|business) development.*|sales (?:manager|specialist|director|representative|consultant|operations|lead|executive|associate|enablement|leader)|(?:head|vp|director|manager)(?: of|,)? (?:sales|marketing|growth|partnerships?)|regional sales|\\p{L}* ?marketing|partner(?:ships?)?(?: \\p{L}+)? (?:manager|lead|director)|alliances?|channel|customer success.*|demand generation|gtm|go[- ]to[- ]market|communications manager|head of communications|brand|content (?:writer|manager|strategist)|seo|ads specialist|customer advocacy|sdr|bdr|commercial (?:manager|director|lead)|country manager|deal desk|(?:territory|engagement|renewals?|campaign) manager|sales|revenue(?! accounting)\\b.*",
    ),
  ],
  [
    "Business & office",
    word(
      "talent|recruit(?:er|ing|ment)|sourcer|sourcing|hr|hrbp|human resources|people (?:partner|operations|business)|payroll|accountant|accounting|finance|financial|fp&a|tax|treasury|controller(?! engineer)|bookkeeper|counsel|legal|lawyer|paralegal|compliance (?:manager|officer|analyst|specialist)|procurement|buyer|purchasing|lease|facilities|facility|office (?:manager|assistant|coordinator|administrator)|workplace|receptionist|(?:executive|personal|administrative) assistant|assistant|admin|resource coordinator|event|logistics|supply chain|warehouse|planner|chief of staff|instructor|real estate|construction",
    ),
  ],
];

const TECHNICAL: [string, RegExp][] = [
  [
    "DevOps & platform",
    word(
      "dev ?-?(?:sec)?ops|(?:ml|ai|llm|fin)ops|sre|site reliability|reliability engineer(?:ing)?|platform(?: \\p{L}+)? (?:engineer(?:ing)?|developer|team|group|lead|architect)|engineer(?:ing)?,? platforms?|(?:software |cloud |data ?center |it )?infrastructure|infra|kubernetes|k8s|cloud(?: \\p{L}+)? (?:engineer|developer|architect|operations)|(?:system|systems|linux|network) administrator|sys ?admin|noc|ci/?cd|build (?:engineer|automation|and test)|production engineer|operations engineer|hpc|cluster|דבאופס",
    ),
  ],
  [
    "AI, ML & data science",
    word(
      "ai|a\\.i\\.|genai|gen ai|ml|mlops|llmops|llms?|machine learning|deep learning|nlp|computer vision|perception|algorithms?|algo|data scien(?:ce|tist|tists)|applied scientist|agentic|agents?|prompt|foundation models?|personali[sz]ation|recommendations?|בינה מלאכותית|אלגוריתמים|אלגוריתמאי(?:ת|/ת|\\.ית)?|למידת מכונה",
    ),
  ],
  [
    "Data engineering & analysis",
    word(
      "data (?:\\p{L}+ )?(?:engineer(?:ing)?|developer|platform|analyst|analytics|architect|infrastructure|warehouse|ops|team lead)|big data|(?:business|bi|product|marketing|operations|research|insights?) analyst|analyst|analytics|bi|business intelligence|database|databases|dba|sql|etl|מפתח(?:/?ת|\\.ת)? bi|אנליסט(?:/?ית|\\.ית)?",
    ),
  ],
  [
    "QA, test & automation",
    word(
      "qa|quality (?:assurance|engineer)|sdet|automation(?: \\p{L}+)? (?:engineer|developer|lead|architect|infrastructure)|(?:engineer|developer),? automation|test(?:ing|er)?(?: \\p{L}+){0,2} (?:engineer|developer|lead|automation|infrastructure|architect)|software (?:test|testing|verification|validation)|tester|validation(?: engineer)?|system tests?|בדיקות|בודק(?:/?ת|\\.ת)?|ולידציה|אוטומציה",
    ),
  ],
  [
    "Solutions & support",
    word(
      "solutions?(?: \\p{L}+){0,2} (?:architect|engineer|consultant|developer|specialist|lead)|solutions? architecture|forward[- ]deployed|fde|(?:pre-?)?sales engineer|pre-?sales|support|service desk|help ?desk|technical account manager|tam|professional services|field (?:\\p{L}+ )?engineer|field cto|implementation|integration engineer|integrator|customer (?:\\p{L}+ )?engineer|customer experience|delivery engineer|deployment(?: \\p{L}+)? engineer|technical consultant|consultant|onboarding|תמיכה|הטמעה|מיישם(?:/?ת|\\.ת)?",
    ),
  ],
  [
    "Systems, network & IT",
    word(
      "systems? (?:\\p{L}+ )?(?:engineer(?:ing)?|architect(?:ure)?|integration|lead|analyst|manager)|computing system|network(?:ing)?|it|information technology|virtuali[sz]ation|netsuite|sap|salesforce|crm|erp|מערכות מידע|רשתות|מהנדס(?:/?ת|\\.ת)? מערכת",
    ),
  ],
  [
    "Embedded & low level",
    word("embedded|firmware|fw|kernel|drivers?|low[- ]level|real[- ]?time|rtos|bsp|compilers?|sonic|linux(?: \\p{L}+)? (?:engineer|developer|software)"),
  ],
  [
    "Chip & hardware",
    word(
      "chip|asic|fpga(?:\\\\cpld)?|vlsi|silicon|soc(?! analyst| engineer)|rtl|dft|serdes|analog|mixed[- ]signal|circuit|physical design|design verification|verification|logic design|layout|cad|emulation|cpu|gpu architect|hardware|hw|board|electrical|electronics?|mechanical|power|signal integrity|optics|optical|electro-?optics?|rf|photonics|npi|equipment|manufacturing|foundry|static timing|packaging|opto ?mechanic\\p{L}*|synthesis|board design|soc power|process engineer|mechatronics|technician|motion control|thermal|npu|אלקטרוניקה|חומרה|מכונות",
    ),
  ],
  [
    "Security",
    word(
      "(?:cyber ?-?)?security|cyber|threat|malware|penetration|pentest(?:er)?|red team|blue team|appsec|soc (?:analyst|engineer)|secops|grc|ciso|vulnerabilit(?:y|ies)|offensive|incident response|detection|identity|סייבר|אבטחת מידע",
    ),
  ],
  ["Backend", word("back ?-?end|microservices|server ?-?side|java|golang|go (?:developer|engineer)|python|node(?:\\.?js)?|distributed systems|בקאנד")],
  ["Frontend, web & mobile", word("front ?-?end|full ?-?stack|web|react|angular|ui|ux|ui/ux|mobile|ios|android|designer|פרונטאנד|פולסטאק|פול סטאק")],
  ["Research", word("research(?:er|ers)?|scientists?|physicist|chemist|postdoc|phd|חוקר(?:/?ת|\\.ת)?|מחקר")],
];

const MAKER = word("engineer|developer|scientist|architect|programmer|technical staff|technical account manager");
const SOFTWARE = word("software|sw|developer|programmer|engineering manager|r&d|c\\+\\+|development engineer|sde|engineering (?:team )?(?:lead|leader|director)|director,? (?:of )?engineering|(?:principal|staff|performance|release) engineer|technical staff|תוכנה|מפתח(?:/?ת|\\.ת)?|מתכנת(?:/?ת|\\.ת)?|תוכניתן");
/** Software whose title does not say which part of it. */
export const GENERAL_SOFTWARE = "Software (general)";
export const TYPE_UNKNOWN = "Other work";

export function workTypesOf(title: string | null | undefined): string[] {
  const text = (title ?? "").replace(/[’`]/g, "'").replace(/\s+/g, " ");
  const business = BUSINESS.find(([, rule]) => rule.test(text))?.[0];
  // "Sales Engineer" and "Scientist, University Talent Acquisition" are
  // technical jobs. A product or project manager stays one.
  if (business && (business === PRODUCT || !MAKER.test(text))) return [business];
  const found = TECHNICAL.filter(([, rule]) => rule.test(text)).map(([name]) => name);
  if (found.length) return found;
  return [SOFTWARE.test(text) ? GENERAL_SOFTWARE : TYPE_UNKNOWN];
}

export const LEVEL_UNKNOWN = "Level not given";

const STUDENT = word("students?|interns?|internships?|סטודנט(?:/?ית|\\.ית)?|מתמחה");
const JUNIOR = word("junior|jr\\.?|graduates?|entry[- ]level|new grads?|associate|early careers?|ג'וניור(?:/?ית|\\.ית)?|זוטר(?:/?ה|\\.ה)?");
const MANAGER = word("director|head|vp|vice president|chief|cto|cio|ciso|manager|managers|general manager|group lead(?:er)?|leader|מנהל(?:/?ת|\\.ת)?");
const LEAD = word("staff|principal|distinguished|lead|tech lead|team lead(?:er)?|architect|fellow|ראש צוות|ארכיטקט(?:/?ית|\\.ית)?");
const SENIOR = word("senior|sr\\.?|snr|experienced|expert|בכיר(?:/?ה|\\.ה)?");
// Titles that carry "manager" without managing people.
const NOT_A_MANAGER = /\b(?:account|product|project|program|programme|partner|marketing|success|community|release|lease|delivery|office|relationship)(?: \p{L}+)? managers?\b/giu;

export function levelOf(title: string | null | undefined): string {
  const text = (title ?? "").replace(/[’`]/g, "'").replace(NOT_A_MANAGER, " ").replace(/\b(?:c[ti]o|ciso) (?:office|operations)\b/gi, " ");
  if (STUDENT.test(text)) return "Student";
  if (MANAGER.test(text)) return "Manager";
  if (LEAD.test(text)) return "Lead, staff & architect";
  if (SENIOR.test(text)) return "Senior";
  if (JUNIOR.test(text)) return "Junior & graduate";
  return LEVEL_UNKNOWN;
}
