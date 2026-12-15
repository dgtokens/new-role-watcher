"""Sort job titles into tracks, and locations into groups.

Tracks
  A track is a kind of role you want, such as "Partnerships" or "Product".
  Two built-in presets are tuned on thousands of real titles:
    partnerships  partner, alliance, channel, ecosystem, ISV, and BD roles
    sales         individual-contributor account executive roles, any territory
  Any other track is defined in config.yml with plain include and exclude phrases.

Location groups
  home        your home area, from the phrases in config.yml (for example Boston)
  remote_us   remote in the US, or remote with no country stated
  other_us    a US location outside your home area
  outside_us  outside the US
  unknown     no usable location
"""
import re

# ------------------------------------------------------------------ preset tracks

INCLUDE = re.compile(
    r'account executive|\bae\b|account manager|account director|sales|business development|partner|alliance'
    r'|channel|ecosystem|\bisv\b|revenue|go[- ]to[- ]market|\bgtm\b|commercial (lead|manager|director)'
    r'|client director|customer growth|expansion|head of growth|strategic accounts|enterprise accounts|founding ae',
    re.I)
EXCLUDE = re.compile(
    r'engineer|engineering|architect|developer|scientist|research|analyst|intern\b|internship|\bbdr\b|\bsdr\b'
    r'|business development rep|sales development|development representative|recruit|talent|people|\bhr\b'
    r'|human resources|counsel|legal|paralegal|attorney|business partner\b(?!ships)|finance partner'
    r'|executive assistant|designer|design\b|product manager|product marketing|marketing manager|partner marketing'
    r'|content|operations|\bops\b|enablement|compensation|payroll|tax\b|data |support|success engineer'
    r'|technical account|solutions consultant|presales|pre-sales|sales engineer|implementation|onboarding'
    r'|payments partner operations|security partner|partner commerciale|investor relations|marketing'
    r'|relations partner|total rewards|rewards partner|deliverability|compliance|product management'
    r'|director of product|systems specialist|(?<!partner )program manager|\bcfo\b|controller|treasury|sourcer'
    r'|recruiting|global mobility|editorial|client value partner|strategic finance|finance & strategy|gtm finance'
    r'|revenue systems|gtm analytics|gtm systems|revenue operations|sales operations|sales enablement|deal desk'
    r'|commission|customer success|\btprm\b|werkstudent|working student|finance lead|social media'
    r'|channel planning|channel lead - youtube|coordinator|administrator|\badmin\b|communications manager'
    r'|insights manager|sales excellence|incident response|solution consultant|readiness|learning|hrbp'
    r'|strategist|strategy & planning|sales finance|revenue strategy|sales training|training specialist|trainer'
    r'|chief of staff|engagement manager|post sales|client partner|account partner|business technology'
    r'|partner technical',
    re.I)
# Notes on the tail of EXCLUDE: titles that contain a partnerships word but are not partnerships roles.
#   "Account Partner" / "Client Partner" are professional-services and consulting sales seats.
#   "Business Technology" is internal IT ("Senior Manager, Business Technology, Sales & Partners").
#   "Partner Technical Manager" is solutions engineering.
# "Partner Account Manager" is the reverse word order and is unaffected.
PARTNER = re.compile(r'partner|alliance|channel|ecosystem|\bisv\b|business development|\bbd\b|agency|agencies'
                     r'|reseller|marketplace', re.I)
# Internal finance jobs ("Accounting Manager", "Senior Accountant"). Kept out of EXCLUDE so
# partner roles that sell to accounting firms ("Channel Partner Manager, Accounting") still match.
FINANCE_ONLY = re.compile(r'accountant|accounting', re.I)
# Individual-contributor sales seats. Territory words (East, West, NYC) are deliberately not filtered.
# Bridge roles (solutions, sales, and GTM engineers) are already dropped by EXCLUDE.
SALES_ROLE = re.compile(r'account executive|account director|sales executive|sales director|\bae\b', re.I)
# Channel AE titles carry a direct number closed with partners, so they count as sales.
# "Partner Account Director" and similar stay partnerships.
CHANNEL_AE = re.compile(r'partner sales executive|channel (account|sales) executive'
                        r'|ecosystem (account|sales) executive|marketplace (account|sales) executive', re.I)
# Sales-only exclusions: SMB, people managers, public sector, and inside sales.
# A leading "Director"/"Senior Director" is a people manager; "Strategic Account Director, X" is kept.
SALES_EXCLUDE = re.compile(r'\bsmb\b|head of|\bvp\b|\brvp\b|vice president|director of|sales manager'
                           r'|^\s*(senior |sr\.? )?director\b|federal|public sector|\bsled\b|state (&|and) local|\bslg\b|government'
                           r'|inside sales', re.I)


def preset_label(title):
    """'partnerships', 'sales' or None for one title, using the tuned preset rules."""
    if not title or not INCLUDE.search(title) or EXCLUDE.search(title):
        return None
    if FINANCE_ONLY.search(title) and not PARTNER.search(title):
        return None
    if CHANNEL_AE.search(title):
        return None if SALES_EXCLUDE.search(title) else "sales"
    if PARTNER.search(title):
        return "partnerships"
    if SALES_ROLE.search(title) and not SALES_EXCLUDE.search(title):
        return "sales"
    return None


PRESETS = {
    "partnerships": {"name": "Partnerships",
                     "queries": ["partner", "alliance", "channel", "ecosystem", "business development", "ISV"]},
    "sales": {"name": "Sales",
              "queries": ["account executive", "account director", "sales executive", "sales"]},
}


def phrase_pattern(phrases):
    """Plain phrases -> one case-insensitive regex. A phrase starting with "re:" is used as a regex.
    Phrases match on word edges, so "ma" matches "Boston, MA" but not "Panama"."""
    parts = []
    for p in phrases or []:
        p = str(p).strip()
        if not p:
            continue
        if p.lower().startswith("re:"):
            parts.append(f"(?:{p[3:].strip()})")
        else:
            # Word edges only where the phrase itself starts or ends with a letter or digit,
            # so ", MA" still matches right after "Boston".
            left = r"(?<![a-z0-9])" if p[0].isalnum() else ""
            right = r"(?![a-z0-9])" if p[-1].isalnum() else ""
            parts.append(left + re.escape(p) + right)
    return re.compile("|".join(parts), re.I) if parts else None


class Track:
    def __init__(self, name, preset=None, include=None, exclude=None, queries=None, locations=None,
                 posted_after=None, max_age_days=None):
        self.name = name
        self.preset = preset
        self.include = phrase_pattern(include)
        self.exclude = phrase_pattern(exclude)
        self.queries = list(queries or [])
        self.locations = set(locations) if locations else None  # None = use the global setting
        self.posted_after = posted_after
        self.max_age_days = max_age_days

    def matches(self, title):
        if not title:
            return False
        if self.preset:
            if preset_label(title) != self.preset:
                return False
            return not (self.exclude and self.exclude.search(title))
        if not self.include or not self.include.search(title):
            return False
        return not (self.exclude and self.exclude.search(title))


def classify(title, tracks):
    """Name of the first track that wants this title, or None."""
    for t in tracks:
        if t.matches(title):
            return t
    return None


# ------------------------------------------------------------------ locations

STATES = (r"AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM"
          r"|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY")
US_HINT = re.compile(
    r"(?-i:, ?(" + STATES + r"))\b|(?i:remote|hybrid) ?[-,:] ?(?-i:(" + STATES + r"))\b|united states|\busa?\b|u\.s\.|north america|americas|\bamer\b|new york|nyc"
    r"|san francisco|\bsf\b|bay area|los angeles|chicago|austin|seattle|denver|dallas|atlanta|miami|washington"
    r"|remote[- ]?us|us[- ]remote|\bus ?- ?(east|west|central)|alabama|alaska|arizona|arkansas|california"
    r"|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky"
    r"|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada"
    r"|new hampshire|new jersey|new mexico|north carolina|north dakota|oklahoma|oregon|pennsylvania"
    r"|rhode island|south carolina|south dakota|tennessee|utah|vermont|virginia|west virginia|wisconsin"
    r"|wyoming|texas|ohio|boston|cambridge, ?ma|indianapolis|st\. louis|salt lake|palo alto|mountain view"
    r"|san mateo|san jose|redwood city|menlo park|sunnyvale|oakland|brooklyn|philadelphia|phoenix|portland"
    r"|nashville|raleigh|minneapolis|detroit|pittsburgh|columbus|charlotte|houston|san diego|irvine|boulder"
    r"|reno|incline village|manhattan|northeast region|^east$|^west$|fort worth|mclean|herndon|reston"
    r"|arlington|bethesda|stamford|\busca\b",
    re.I)
NON_US = re.compile(
    r"london|united kingdom|\buk\b|ireland|dublin|germany|berlin|munich|france|paris|spain|madrid|barcelona"
    r"|netherlands|amsterdam|sweden|stockholm|denmark|copenhagen|norway|oslo|finland|helsinki|poland|warsaw"
    r"|lithuania|vilnius|israel|tel aviv|\bindia\b|bengaluru|bangalore|pune|mumbai|delhi|hyderabad|singapore"
    r"|japan|tokyo|korea|seoul|australia|sydney|melbourne|new zealand|canada|toronto|vancouver|montreal"
    r"|brazil|são paulo|sao paulo|mexico|argentina|colombia|chile|emea|apac|apj|japac|anz|latam|europe|\beu\b"
    r"|dubai|uae|saudi|hong kong|china|taiwan|philippines|manila|vietnam|indonesia|jakarta|thailand|bangkok"
    r"|south africa|switzerland|zurich|italy|milan|portugal|lisbon|belgium|austria|vienna|skopje|pristina"
    r"|slovakia|herzliya|czech|prague|romania|bulgaria|estonia|latvia|ukraine|turkey|istanbul|kazakhstan"
    r"|almaty|malaysia|kuala lumpur|adelaide|perth|brisbane|auckland|nigeria|lagos|kenya|nairobi|egypt|cairo"
    r"|morocco|peru|lima|costa rica|uruguay|serbia|belgrade|croatia|zagreb|greece|athens|hungary|budapest"
    r"|riyadh|ksa|qatar|doha|abu dhabi|pakistan|bangladesh|sri lanka|ontario|quebec|british columbia|alberta"
    r"|calgary|ottawa|edmonton|bogot|buenos aires|santiago|monterrey|guadalajara|cdmx|nordics|dach|benelux"
    r"|iberia|asia|canberra|taipei|birmingham|leeds|manchester|monza|dakar|senegal|ivory coast|hangzhou"
    r"|shanghai|beijing|shenzhen|\bcn\b|united arab emirates|bucharest|krakow|wroclaw|gurgaon|gurugram|noida"
    r"|chennai|kolkata|ahmedabad|jaipur|ho chi minh|hanoi|osaka|rio de janeiro|wien|rome|basel|geneva"
    r"|lausanne|iceland|cyprus|malta|rwanda|kigali|liverpool|blackpool|swansea|plymouth|southampton"
    r"|canterbury|gloucester|staines|brussels|soborg|hamburg|frankfurt|cologne|düsseldorf|dusseldorf|lyon"
    r"|rotterdam|edinburgh|glasgow|bristol|cardiff|belfast|cork|galway"
    r"|, ?(GB|AT|BE|DK|DE|DEU|FR|FRA|GBR|NL|NLD|ES|ESP|IT|ITA|SE|SWE|CH|CHE|IE|IRL|PL|POL|IN|IND|JP|JPN|SG|SGP"
    r"|AU|AUS|CA|CAN|BR|BRA|MX|MEX|AE|ARE|KR|KOR|PH|PHL)\b(?!,? ?(usa|united states))",
    re.I)
REMOTE = re.compile(r"remote|anywhere|distributed|work from home|wfh", re.I)
COUNTRY_ONLY = re.compile(r"^\s*(united states( of america)?|usa|us|u\.s\.?|north america|americas|amer|namer)"
                          r"\s*(\(.*\))?\s*$", re.I)
GENERIC_REMOTE = re.compile(r"[\s\-,()]*((remote|anywhere|distributed|global|worldwide)[\s\-,()]*)+", re.I)

GROUPS = ("home", "remote_us", "other_us", "outside_us", "unknown")


def _us(s):
    return bool(US_HINT.search(s))


def _non_us(s):
    return bool(NON_US.search(s)) and not _us(s)


def location_group(loc, title="", remote_flag=None, home=None):
    """One of GROUPS. `home` is a compiled pattern for your home area, or None."""
    loc = loc or ""
    segs = [x.strip() for x in re.split(r";|\bor\b|\|", loc) if x.strip()] or [""]
    generic = lambda x: bool(GENERIC_REMOTE.fullmatch(x))  # "Remote", "Remote - Remote", "Anywhere"
    if home is not None and (home.search(title or "") or any(home.search(x) for x in segs)):
        return "home"
    if NON_US.search(title or "") and not US_HINT.search(title or "") and not any(_us(x) for x in segs):
        return "outside_us"
    named = [x for x in segs if x and not generic(x)]
    if not named and any(re.fullmatch(r"\s*remote\s*-\s*remote\s*", x, re.I) for x in segs):
        return "unknown"  # global remote, country not stated
    has_remote = remote_flag or any(REMOTE.search(x) for x in segs)
    if has_remote:
        if named and all(_non_us(x) for x in named):
            return "outside_us"
        if any(_us(x) for x in named) or not named:
            us_remote = (any(REMOTE.search(x) and _us(x) for x in named) or remote_flag or not named
                         or any(generic(x) for x in segs))
            return "remote_us" if us_remote else "other_us"
    if named and all(COUNTRY_ONLY.match(x) for x in named):
        return "remote_us"
    if any(_us(x) for x in named):
        return "other_us"
    if named and all(_non_us(x) for x in named):
        return "outside_us"
    return "unknown"
