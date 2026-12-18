// Place names -> country, for reading countries out of job locations. Names are accent-folded and
// lower-case ("Göteborg" -> "goteborg"); spaces also stand for hyphens ("Baden-Württemberg").
// Each line is "canonical country: name|name|...". Canonical names are what search compares (and
// what the search index buckets jobs by), so existing ones must not change.
//
// Left out on purpose: names that are common words or people's names ("island", "chad"), and cities
// shared by places in several countries with no clear winner ("cambridge", "birmingham",
// "richmond", "victoria", "hamilton"). A US town with a European name ("Paris, TX") is still read
// right because its state code outweighs the city (see country.ts).

const COUNTRIES = `
united states: united states|united states of america|usa|u s a|u s|estados unidos|etats unis|vereinigte staaten|stati uniti|verenigde staten
united kingdom: united kingdom|uk|great britain|britain|england|scotland|wales|northern ireland|royaume uni|vereinigtes konigreich|reino unido|regno unito|verenigd koninkrijk|storbritannien|zjednoczone krolestwo
canada: canada|kanada
australia: australia|australie|australien
new zealand: new zealand|aotearoa|nouvelle zelande|neuseeland
germany: germany|deutschland|allemagne|alemania|germania|duitsland|tyskland|niemcy|nemecko|saksa|federal republic of germany|bundesrepublik deutschland
france: france|frankrijk|frankreich|francia|frankrike|francja|french republic|republique francaise
spain: spain|espana|espagne|spanien|spagna|spanje|hiszpania|kingdom of spain|reino de espana
italy: italy|italia|italie|italien|italian republic|repubblica italiana|wlochy
netherlands: netherlands|the netherlands|holland|nederland|pays bas|niederlande|paises bajos|paesi bassi|kingdom of the netherlands
belgium: belgium|belgie|belgique|belgien|belgica|belgio
sweden: sweden|sverige|suede|schweden|suecia|svezia|zweden|ruotsi|szwecja
norway: norway|norge|noreg|norvege|norwegen|noruega|norvegia|noorwegen|norja
denmark: denmark|danmark|danemark|daenemark|dinamarca|danimarca|denemarken|tanska
finland: finland|suomi|finlande|finnland|finlandia
iceland: iceland|islande|islandia
ireland: ireland|republic of ireland|eire|irlande|irland|irlanda
switzerland: switzerland|schweiz|suisse|svizzera|suiza|zwitserland|swiss confederation|confederation suisse
austria: austria|osterreich|oesterreich|autriche|oostenrijk
portugal: portugal|portuguese republic
luxembourg: luxembourg|luxemburg|letzebuerg|grand duchy of luxembourg
poland: poland|polska|pologne|polen|polonia
czechia: czechia|czech republic|cesko|ceska republika|tschechien|republique tcheque
slovakia: slovakia|slovensko|slovak republic|slowakei|slovaquie
hungary: hungary|magyarorszag|ungarn|hongrie|hungria
romania: romania|rumanien|roumanie
bulgaria: bulgaria|bulgarien|bulgarie|balgariya
greece: greece|hellenic republic|hellas|ellada|griechenland|grece|grecia
cyprus: cyprus|kypros|kibris|zypern|chypre|chipre|cipro
malta: malta|malte
croatia: croatia|hrvatska|kroatien|croatie|croacia
slovenia: slovenia|slovenija|slowenien|slovenie
serbia: serbia|srbija|serbien
bosnia and herzegovina: bosnia and herzegovina|bosnia herzegovina|bosnia|bosna i hercegovina
montenegro: montenegro|crna gora
north macedonia: north macedonia|macedonia|severna makedonija
albania: albania|shqiperia
kosovo: kosovo
lithuania: lithuania|lietuva|litauen|lituanie
latvia: latvia|latvija|lettland|lettonie
estonia: estonia|eesti|estland|estonie
ukraine: ukraine|ukraina
moldova: moldova|republic of moldova
belarus: belarus
russia: russia|russian federation|rossiya
georgia (country): sakartvelo|republic of georgia
armenia: armenia
azerbaijan: azerbaijan
kazakhstan: kazakhstan
uzbekistan: uzbekistan
kyrgyzstan: kyrgyzstan
mongolia: mongolia
turkiye: turkiye|turkey|turkei|turquie|turquia
israel: israel
palestine: palestine|west bank|gaza
jordan: jordan|hashemite kingdom of jordan
lebanon: lebanon|liban
syria: syria
iraq: iraq|kurdistan region
iran: iran
qatar: qatar
kuwait: kuwait
bahrain: bahrain
oman: oman|sultanate of oman
united arab emirates: united arab emirates|uae|u a e|emirates
saudi arabia: saudi arabia|ksa|kingdom of saudi arabia
yemen: yemen
egypt: egypt|misr|egypte|agypten
morocco: morocco|maroc|marokko|marruecos
tunisia: tunisia|tunisie
algeria: algeria|algerie
libya: libya
india: india|bharat|inde|indien
pakistan: pakistan
bangladesh: bangladesh
sri lanka: sri lanka
nepal: nepal
maldives: maldives
bhutan: bhutan
afghanistan: afghanistan
china: china|prc|p r china|peoples republic of china|people s republic of china|mainland china|zhongguo|chine|volksrepublik china
hong kong: hong kong|hongkong|hong kong sar|hksar
macau: macau|macao
taiwan: taiwan|taiwan roc|chinese taipei
japan: japan|nippon|japon|giappone
south korea: south korea|korea|republic of korea|coree du sud|sudkorea
singapore: singapore|singapur|singapour
malaysia: malaysia|malaisie
indonesia: indonesia|indonesie
philippines: philippines|pilipinas|filipinas
thailand: thailand|thailande
vietnam: vietnam|viet nam
cambodia: cambodia
laos: laos|lao pdr
myanmar: myanmar|burma
brunei: brunei
papua new guinea: papua new guinea
fiji: fiji
mexico: mexico|mejico|mexique|mexiko|estados unidos mexicanos
guatemala: guatemala
belize: belize
honduras: honduras
el salvador: el salvador
nicaragua: nicaragua
costa rica: costa rica
panama: panama
cuba: cuba
dominican republic: dominican republic|republica dominicana
jamaica: jamaica
haiti: haiti
trinidad and tobago: trinidad and tobago|trinidad
bahamas: bahamas
barbados: barbados
brazil: brazil|brasil|bresil|brasilien
argentina: argentina|argentine|argentinien
chile: chile|chili
colombia: colombia|kolumbien|colombie
peru: peru|perou
ecuador: ecuador|equateur
bolivia: bolivia|bolivie
paraguay: paraguay
uruguay: uruguay
venezuela: venezuela
south africa: south africa|rsa|suid afrika|afrique du sud|sudafrika
nigeria: nigeria
kenya: kenya
ghana: ghana
ethiopia: ethiopia
uganda: uganda
tanzania: tanzania
rwanda: rwanda
senegal: senegal
cameroon: cameroon|cameroun
ivory coast: ivory coast|cote d ivoire
zambia: zambia
zimbabwe: zimbabwe
botswana: botswana
namibia: namibia
mozambique: mozambique
angola: angola
madagascar: madagascar
mauritius: mauritius|ile maurice
sudan: sudan
south sudan: south sudan
somalia: somalia
democratic republic of the congo: democratic republic of the congo|dr congo|drc
republic of the congo: republic of the congo|congo brazzaville
benin: benin
togo: togo
burkina faso: burkina faso
sierra leone: sierra leone
liberia: liberia
malawi: malawi
lesotho: lesotho
eswatini: eswatini|swaziland
eritrea: eritrea
djibouti: djibouti
gabon: gabon
`;

// First-level regions: states, provinces, counties, län... Each points at its country.
const REGIONS = `
united states: alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york state|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|washington state|west virginia|wisconsin|wyoming|district of columbia|washington dc|washington d c|puerto rico|san juan pr|bayamon|ponce|mayaguez|caguas|new england|bay area|san francisco bay area|silicon valley|long island|puget sound|tri state area|dmv area
canada: ontario|quebec|british columbia|alberta|manitoba|saskatchewan|nova scotia|new brunswick|newfoundland|newfoundland and labrador|prince edward island|yukon|nunavut|northwest territories|greater toronto area|gta
australia: new south wales|queensland|western australia|south australia|tasmania|northern territory|australian capital territory
united kingdom: greater london|west midlands|east midlands|west yorkshire|south yorkshire|north yorkshire|yorkshire|greater manchester|merseyside|lancashire|cornwall|devon|cambridgeshire|oxfordshire|berkshire|hertfordshire|buckinghamshire|gloucestershire|warwickshire|leicestershire|nottinghamshire|derbyshire|staffordshire|cheshire|lincolnshire|wiltshire|dorset|northumberland|cumbria|shropshire|worcestershire|northamptonshire|bedfordshire|herefordshire|east sussex|west sussex|tyne and wear|county durham|east anglia|home counties
germany: bayern|bavaria|baden wurttemberg|baden wuerttemberg|nordrhein westfalen|north rhine westphalia|nrw|hessen|hesse|niedersachsen|lower saxony|sachsen|saxony|sachsen anhalt|saxony anhalt|thuringen|thuringia|brandenburg|mecklenburg vorpommern|schleswig holstein|rheinland pfalz|rhineland palatinate|saarland
netherlands: noord holland|north holland|zuid holland|south holland|noord brabant|north brabant|brabant|gelderland|overijssel|limburg|friesland|fryslan|groningen|drenthe|flevoland|zeeland|randstad
belgium: flanders|vlaanderen|wallonia|wallonie|brussels capital region|oost vlaanderen|west vlaanderen|vlaams brabant|brabant wallon
switzerland: vaud|ticino|zug|aargau|st gallen|graubunden|valais|wallis
austria: tirol|tyrol|steiermark|styria|oberosterreich|upper austria|niederosterreich|lower austria|karnten|carinthia|vorarlberg|burgenland
sweden: norrbotten|vasterbotten|jamtland|dalarna|varmland|smaland
india: karnataka|maharashtra|tamil nadu|telangana|andhra pradesh|kerala|gujarat|rajasthan|uttar pradesh|west bengal|haryana|delhi ncr|ncr|madhya pradesh|odisha|bihar|goa|jharkhand|chhattisgarh|assam|uttarakhand|himachal pradesh
china: jiangsu|guangdong|zhejiang|shandong|sichuan|hubei|hunan|henan|fujian|anhui|hebei|liaoning|shaanxi|shanxi|jiangxi|yunnan|guangxi|heilongjiang|jilin|inner mongolia|hainan|guizhou|gansu
spain: catalonia|cataluna|catalunya|andalusia|andalucia|comunidad de madrid|comunidad valenciana|basque country|pais vasco|euskadi|galicia|castilla y leon|castilla la mancha|aragon|asturias|navarra|murcia|canarias|canary islands|islas baleares|balearic islands|cantabria|extremadura
italy: lombardia|lombardy|lazio|piemonte|piedmont|veneto|emilia romagna|toscana|tuscany|campania|sicilia|sicily|puglia|apulia|liguria|sardegna|sardinia|calabria|friuli venezia giulia|trentino|marche|abruzzo|umbria
france: ile de france|auvergne rhone alpes|provence alpes cote d azur|provence|occitanie|nouvelle aquitaine|bretagne|brittany|normandie|normandy|hauts de france|grand est|pays de la loire|bourgogne franche comte|centre val de loire|corse|corsica|alsace
poland: mazowieckie|malopolskie|slaskie|wielkopolskie|dolnoslaskie|pomorskie|lodzkie|zachodniopomorskie|lubelskie|podkarpackie|kujawsko pomorskie
brazil: minas gerais|parana|santa catarina|rio grande do sul|bahia|pernambuco|ceara|goias|espirito santo
mexico: jalisco|nuevo leon|ciudad de mexico|cdmx|estado de mexico|queretaro|guanajuato|puebla|yucatan|baja california|sonora|chihuahua|coahuila|aguascalientes|quintana roo
philippines: metro manila|ncr philippines|cebu|luzon|mindanao|visayas|calabarzon
slovenia: osrednjeslovenska
`;

// Major job-market cities (and a few metro names). Cities of the same name elsewhere are either much
// smaller or come with a state/province code, which outweighs the city.
const CITIES = `
united states: new york|new york city|nyc|manhattan|brooklyn|queens|bronx|staten island|los angeles|san francisco|san jose|san diego|sacramento|oakland|palo alto|mountain view|sunnyvale|santa clara|menlo park|redwood city|cupertino|fremont|irvine|pasadena|long beach|santa monica|berkeley|san mateo|burbank|anaheim|fresno|seattle|bellevue|redmond|tacoma|spokane|chicago|houston|dallas|austin|san antonio|fort worth|el paso|plano|irving|phoenix|scottsdale|tempe|mesa|tucson|philadelphia|pittsburgh|boston|cambridge ma|atlanta|miami|orlando|tampa|jacksonville|fort lauderdale|denver|boulder|colorado springs|detroit|ann arbor|minneapolis|saint paul|st paul|st louis|saint louis|kansas city|omaha|milwaukee|madison wi|indianapolis|columbus ohio|cleveland|cincinnati|louisville|nashville|memphis|knoxville|charlotte|raleigh|durham nc|greensboro|baltimore|annapolis|richmond va|arlington va|alexandria va|reston|mclean|tysons|herndon|norfolk va|virginia beach|salt lake city|provo|las vegas|reno|albuquerque|new orleans|baton rouge|birmingham al|oklahoma city|tulsa|little rock|des moines|honolulu|anchorage|boise|portland or|providence|hartford|new haven|stamford|jersey city|newark|princeton|buffalo|rochester ny|albany ny|syracuse|charleston sc|columbia sc|greenville sc|savannah|chattanooga|lexington ky|wilmington de|washington dc metro|dc metro
canada: toronto|montreal|vancouver|calgary|edmonton|ottawa|winnipeg|quebec city|mississauga|brampton|markham|waterloo|kitchener|burnaby|surrey bc|halifax|saskatoon|regina|victoria bc|london ontario|oakville|richmond hill|vaughan|gatineau|laval
united kingdom: reading|london|central london|city of london|manchester|leeds|liverpool|glasgow|edinburgh|bristol|sheffield|newcastle upon tyne|newcastle|nottingham|leicester|coventry|cardiff|belfast|aberdeen|dundee|swansea|brighton|southampton|portsmouth|oxford|milton keynes|reading uk|york uk|exeter|norwich uk|bath|canary wharf|croydon|slough|guildford|basingstoke|warrington|stockport|salford|bradford|wolverhampton|derby|stoke on trent|sunderland|middlesbrough|hull|kingston upon hull|luton|watford|crawley|swindon|cheltenham|gloucester|ipswich|chelmsford|colchester|peterborough|northampton
ireland: dublin|cork|galway|limerick|waterford
germany: berlin|munich|munchen|muenchen|hamburg|frankfurt|frankfurt am main|cologne|koln|koeln|dusseldorf|duesseldorf|stuttgart|leipzig|dresden|nuremberg|nurnberg|nuernberg|hannover|hanover|bremen|essen|dortmund|duisburg|bochum|wuppertal|bielefeld|bonn|mannheim|karlsruhe|wiesbaden|augsburg|freiburg|heidelberg|mainz|aachen|kiel|rostock|magdeburg|erfurt|potsdam|regensburg|ingolstadt|wolfsburg|braunschweig|munster|muenster|darmstadt|ulm|kassel|halle saale|chemnitz|saarbrucken|oldenburg|osnabruck|paderborn|gutersloh|walldorf|eschborn|ludwigshafen|leverkusen
france: paris|lyon|marseille|toulouse|nice|nantes|strasbourg|montpellier|bordeaux|lille|rennes|reims|grenoble|dijon|angers|nimes|clermont ferrand|le mans|aix en provence|brest|tours|amiens|limoges|annecy|perpignan|metz|besancon|orleans|rouen|caen|nancy|la defense|boulogne billancourt|issy les moulineaux|levallois perret|neuilly sur seine|saint denis|nanterre|courbevoie|sophia antipolis|montrouge|massy|saclay|versailles
netherlands: amsterdam|rotterdam|the hague|den haag|s gravenhage|utrecht|eindhoven|groningen city|tilburg|almere|breda|nijmegen|arnhem|haarlem|enschede|amersfoort|apeldoorn|zwolle|leiden|maastricht|delft|hilversum|schiphol|amstelveen|hoofddorp|zaandam|leeuwarden|den bosch|s hertogenbosch|venlo|deventer|alkmaar|zoetermeer|dordrecht
belgium: brussels|bruxelles|brussel|antwerp|antwerpen|anvers|ghent|gent|charleroi|liege|bruges|brugge|namur|leuven|louvain|mechelen|hasselt|kortrijk|wavre|zaventem|mons
luxembourg: luxembourg city|esch sur alzette
switzerland: zurich|geneva|geneve|genf|basel|bale|bern|berne|lausanne|lucerne|luzern|winterthur|lugano|st gallen city|baar|schaffhausen|fribourg|neuchatel
austria: vienna|wien|graz|linz|salzburg|innsbruck|klagenfurt|villach|wels|sankt polten|st polten|dornbirn
denmark: copenhagen|kobenhavn|aarhus|odense|aalborg|esbjerg|kongens lyngby|lyngby|billund|herning
sweden: stockholm|gothenburg|goteborg|malmo|uppsala|linkoping|vasteras|orebro|norrkoping|helsingborg|jonkoping|umea|lund|boras|sundsvall|gavle|lulea|kista|solna|sodertalje|karlstad|vaxjo|halmstad|kalmar|ostersund|trollhattan|skelleftea|kiruna|nacka|sollentuna
norway: oslo|bergen|trondheim|stavanger|drammen|fredrikstad|kristiansand|tromso|sandnes|asker|baerum|lysaker|fornebu
finland: helsinki|espoo|tampere|vantaa|oulu|turku|jyvaskyla|lahti|kuopio
iceland: reykjavik
spain: madrid|barcelona|valencia|seville|sevilla|zaragoza|malaga|murcia city|palma|palma de mallorca|las palmas|bilbao|alicante|cordoba spain|valladolid|vigo|gijon|a coruna|la coruna|granada|vitoria|san sebastian|donostia|santander|pamplona|salamanca|tarragona|girona|castellon|sant cugat|alcobendas|getafe|leganes
portugal: lisbon|lisboa|porto|oporto|braga|coimbra|funchal|aveiro|faro|setubal|amadora
italy: rome|roma|milan|milano|turin|torino|florence italy|firenze|bologna|genoa|genova|palermo|bari|catania|verona|padua|padova|trieste|brescia|parma|modena|reggio emilia|bergamo|vicenza|trento|ancona|pisa|cagliari|monza|como|udine|perugia|varese
greece: athens|athina|thessaloniki|patras|heraklion|larissa|piraeus
cyprus: nicosia|limassol|larnaca|paphos|lefkosia
malta: valletta|sliema|st julians|birkirkara|gzira|msida|mosta
poland: warsaw|warszawa|krakow|cracow|wroclaw|lodz|poznan|gdansk|gdynia|szczecin|bydgoszcz|lublin|katowice|bialystok|rzeszow|torun|gliwice|czestochowa|opole|kielce|olsztyn
czechia: prague|praha|brno|ostrava|plzen|pilsen|olomouc|liberec|hradec kralove|ceske budejovice|pardubice
slovakia: bratislava|kosice|zilina|nitra|presov|banska bystrica|trnava
hungary: budapest|debrecen|szeged|miskolc|pecs|gyor|kecskemet|szekesfehervar
romania: bucharest|bucuresti|cluj napoca|cluj|timisoara|iasi|brasov|constanta|craiova|oradea|sibiu
bulgaria: sofia|plovdiv|varna|burgas|ruse|stara zagora
croatia: zagreb|split|rijeka|osijek|zadar
slovenia: ljubljana|maribor|celje|kranj|koper
serbia: belgrade|beograd|novi sad|nis|kragujevac
bosnia and herzegovina: sarajevo|banja luka|mostar|tuzla
north macedonia: skopje
albania: tirana|durres
montenegro: podgorica
kosovo: pristina|prishtina
lithuania: vilnius|kaunas|klaipeda|siauliai|panevezys
latvia: riga|daugavpils|liepaja|jelgava|jurmala
estonia: tallinn|tartu|narva|parnu
ukraine: kyiv|kiev|lviv|kharkiv|odesa|odessa|dnipro|zaporizhzhia|vinnytsia|ivano frankivsk
moldova: chisinau
belarus: minsk
russia: moscow|moskva|saint petersburg russia|novosibirsk|yekaterinburg|kazan|nizhny novgorod
georgia (country): tbilisi|batumi
armenia: yerevan
azerbaijan: baku
kazakhstan: almaty|astana|nur sultan
uzbekistan: tashkent
turkiye: istanbul|ankara|izmir|bursa|antalya|adana|gaziantep|konya|kocaeli
israel: tel aviv|tel aviv yafo|jerusalem|haifa|herzliya|ramat gan|petah tikva|netanya|beer sheva|rehovot|raanana|kfar saba|hod hasharon|yokneam|caesarea
jordan: amman|irbid|aqaba
lebanon: beirut
iraq: baghdad|erbil|basra
qatar: doha|lusail|al rayyan
kuwait: kuwait city
bahrain: manama
oman: muscat
united arab emirates: dubai|abu dhabi|sharjah|ajman|ras al khaimah|fujairah|al ain
saudi arabia: riyadh|jeddah|dammam|khobar|al khobar|mecca|makkah|medina|madinah|dhahran|neom|jubail|tabuk
egypt: cairo|alexandria egypt|giza|new cairo|6th of october|sheikh zayed city
morocco: casablanca|rabat|marrakech|marrakesh|tangier|tanger|fes|agadir
tunisia: tunis|sfax|sousse
algeria: algiers|oran
india: bangalore|bengaluru|mumbai|bombay|delhi|new delhi|hyderabad|chennai|madras|pune|kolkata|calcutta|gurgaon|gurugram|noida|greater noida|ahmedabad|jaipur|kochi|cochin|thiruvananthapuram|trivandrum|coimbatore|chandigarh|mohali|indore|nagpur|lucknow|bhubaneswar|visakhapatnam|vizag|vadodara|surat|mysore|mysuru|mangalore|navi mumbai|thane|faridabad|ghaziabad|kanpur|patna|bhopal
pakistan: karachi|lahore|islamabad|rawalpindi|faisalabad|peshawar|multan
bangladesh: dhaka|chittagong|chattogram
sri lanka: colombo|kandy
nepal: kathmandu|lalitpur|pokhara
china: beijing|shanghai|shenzhen|guangzhou|hangzhou|chengdu|suzhou|nanjing|wuhan|xian|xi an|tianjin|chongqing|qingdao|dalian|xiamen|ningbo|hefei|changsha|zhengzhou|shenyang|jinan|kunming|dongguan|foshan|wuxi|changzhou|fuzhou|harbin|zhuhai|nantong|shijiazhuang|nanchang|taiyuan
hong kong: kowloon|tsim sha tsui|central hong kong|kwun tong|quarry bay|causeway bay|wan chai
macau: cotai
taiwan: taipei|new taipei|taichung|kaohsiung|hsinchu|tainan|taoyuan|keelung
japan: tokyo|osaka|yokohama|kyoto|nagoya|kobe|fukuoka|sapporo|sendai|kawasaki|saitama|chiba|hiroshima|kitakyushu|shibuya|shinjuku|minato|chiyoda|tsukuba
south korea: seoul|busan|incheon|daegu|daejeon|gwangju|suwon|seongnam|pangyo|ulsan|pohang|changwon
singapore: jurong|tampines|one north
malaysia: kuala lumpur|petaling jaya|penang|george town|johor bahru|cyberjaya|shah alam|putrajaya|kota kinabalu|kuching|ipoh|subang jaya|selangor|bayan lepas
indonesia: jakarta|surabaya|bandung|medan|bali|denpasar|semarang|yogyakarta|tangerang|bekasi|makassar
philippines: manila|makati|taguig|pasig|quezon city|cebu city|davao|mandaluyong|bonifacio global city|bgc|paranaque|alabang|clark
thailand: bangkok|chiang mai|phuket|pattaya|chonburi|nonthaburi
vietnam: ho chi minh city|ho chi minh|saigon|hanoi|ha noi|da nang|danang|hai phong|can tho
cambodia: phnom penh|siem reap
myanmar: yangon|mandalay
australia: sydney|melbourne|brisbane|perth|adelaide|canberra|gold coast|newcastle nsw|hobart|darwin|geelong|townsville|cairns|wollongong|parramatta|north sydney|macquarie park|sunshine coast|toowoomba|ballarat|bendigo|launceston
new zealand: auckland|wellington|christchurch|hamilton nz|dunedin|tauranga|palmerston north|nelson nz|queenstown
mexico: mexico city|ciudad de mexico city|guadalajara|monterrey|puebla city|tijuana|leon guanajuato|queretaro city|merida mexico|cancun|san luis potosi|aguascalientes city|toluca|chihuahua city|hermosillo|saltillo|mexicali|culiacan|zapopan|santa fe mexico
guatemala: guatemala city|ciudad de guatemala
el salvador: san salvador
honduras: tegucigalpa|san pedro sula
nicaragua: managua
costa rica: san jose costa rica|heredia|alajuela|escazu|cartago
panama: panama city|ciudad de panama
dominican republic: santo domingo|santiago de los caballeros|punta cana
jamaica: kingston jamaica|montego bay
brazil: sao paulo|rio de janeiro|brasilia|belo horizonte|curitiba|porto alegre|recife|salvador bahia|fortaleza|campinas|florianopolis|goiania|manaus|belem|vitoria brazil|santos|sao jose dos campos|joinville|ribeirao preto|sorocaba|uberlandia|barueri|osasco
argentina: buenos aires|cordoba argentina|rosario|mendoza|la plata|mar del plata|tucuman
chile: santiago|santiago de chile|valparaiso|vina del mar|concepcion|antofagasta
colombia: bogota|medellin|cali|barranquilla|cartagena|bucaramanga|pereira|manizales
peru: lima|arequipa|trujillo|cusco
ecuador: quito|guayaquil|cuenca
bolivia: la paz|santa cruz de la sierra|cochabamba
paraguay: asuncion
uruguay: montevideo|punta del este
venezuela: caracas|maracaibo|valencia venezuela
south africa: johannesburg|cape town|durban|pretoria|port elizabeth|gqeberha|sandton|centurion|midrand|stellenbosch|bloemfontein|east london sa|polokwane|nelspruit|mbombela
nigeria: lagos|abuja|port harcourt|ibadan|kano|benin city|enugu
kenya: nairobi|mombasa|kisumu|nakuru
ghana: accra|kumasi|tema
ethiopia: addis ababa
uganda: kampala|entebbe
tanzania: dar es salaam|dodoma|arusha|zanzibar
rwanda: kigali
senegal: dakar
cameroon: douala|yaounde
ivory coast: abidjan
zambia: lusaka
zimbabwe: harare|bulawayo
botswana: gaborone
namibia: windhoek
mozambique: maputo
angola: luanda
madagascar: antananarivo
mauritius: port louis|ebene|quatre bornes
democratic republic of the congo: kinshasa|lubumbashi
malawi: lilongwe|blantyre
`;

function parse(block: string): Map<string, string> {
  const byName = new Map<string, string>();
  for (const line of block.split('\n')) {
    const separator = line.indexOf(':');
    if (separator <= 0) continue;
    const country = line.slice(0, separator).trim();
    for (const name of line.slice(separator + 1).split('|')) {
      const normalized = name.trim();
      if (normalized && !byName.has(normalized)) byName.set(normalized, country);
    }
  }
  return byName;
}

/** Country names and aliases -> canonical country. */
export const COUNTRY_BY_NAME = parse(COUNTRIES);
/** States, provinces, counties... -> country. */
export const COUNTRY_BY_REGION = parse(REGIONS);
/** Major cities -> country. */
export const COUNTRY_BY_CITY = parse(CITIES);

/**
 * ISO 3166 two-letter codes (upper case in the location, e.g. "US-TX-Austin", "Remote - GB").
 * Codes that are also US state codes are listed in SHARED_WITH_US_STATES instead.
 */
export const COUNTRY_BY_ISO2: Record<string, string> = {
  US: 'united states', GB: 'united kingdom', UK: 'united kingdom', FR: 'france', ES: 'spain', IT: 'italy', NL: 'netherlands',
  SE: 'sweden', DK: 'denmark', FI: 'finland', IE: 'ireland', CH: 'switzerland', 
  PL: 'poland', CZ: 'czechia', SK: 'slovakia', HU: 'hungary', RO: 'romania', BG: 'bulgaria', GR: 'greece',
  CY: 'cyprus', HR: 'croatia', SI: 'slovenia', RS: 'serbia', BA: 'bosnia and herzegovina', LT: 'lithuania', LV: 'latvia',
  EE: 'estonia', UA: 'ukraine', LU: 'luxembourg', TR: 'turkiye', AE: 'united arab emirates', QA: 'qatar',
  KW: 'kuwait', BH: 'bahrain', OM: 'oman', EG: 'egypt', JO: 'jordan', LB: 'lebanon', CN: 'china', HK: 'hong kong', TW: 'taiwan',
  JP: 'japan', KR: 'south korea', SG: 'singapore', MY: 'malaysia', TH: 'thailand', VN: 'vietnam', PH: 'philippines',
  NZ: 'new zealand', AU: 'australia', ZA: 'south africa', NG: 'nigeria', KE: 'kenya', GH: 'ghana', BR: 'brazil', MX: 'mexico',
  CL: 'chile', PE: 'peru', UY: 'uruguay', CR: 'costa rica', DO: 'dominican republic', EC: 'ecuador',
  BO: 'bolivia', PY: 'paraguay', VE: 'venezuela', GT: 'guatemala', PK: 'pakistan', BD: 'bangladesh', LK: 'sri lanka',
  NP: 'nepal', RU: 'russia', BY: 'belarus', KZ: 'kazakhstan', GE: 'georgia (country)', AM: 'armenia', MK: 'north macedonia',
  AL: 'albania', MA: 'morocco', TN: 'tunisia', DZ: 'algeria', MT: 'malta', IN: 'india', ID: 'indonesia',
  IL: 'israel', CA: 'canada', DE: 'germany', CO: 'colombia', AR: 'argentina', PA: 'panama', MD: 'moldova', ME: 'montenegro',
  MN: 'mongolia', MO: 'macau', LA: 'laos', AZ: 'azerbaijan', GA: 'gabon', SC: 'seychelles', SD: 'sudan', NE: 'niger',
  NC: 'new caledonia', VA: 'vatican city', KY: 'cayman islands', MS: 'montserrat',
};

/** ISO 3166 three-letter codes. */
export const COUNTRY_BY_ISO3: Record<string, string> = {
  USA: 'united states', GBR: 'united kingdom', CAN: 'canada', AUS: 'australia', NZL: 'new zealand', DEU: 'germany', FRA: 'france',
  ESP: 'spain', ITA: 'italy', NLD: 'netherlands', BEL: 'belgium', SWE: 'sweden', NOR: 'norway', DNK: 'denmark', FIN: 'finland',
  IRL: 'ireland', CHE: 'switzerland', AUT: 'austria', PRT: 'portugal', POL: 'poland', CZE: 'czechia', HUN: 'hungary',
  ROU: 'romania', BGR: 'bulgaria', GRC: 'greece', HRV: 'croatia', SVN: 'slovenia', SVK: 'slovakia', LTU: 'lithuania',
  LVA: 'latvia', UKR: 'ukraine', LUX: 'luxembourg', TUR: 'turkiye', ISR: 'israel', ARE: 'united arab emirates',
  SAU: 'saudi arabia', QAT: 'qatar', EGY: 'egypt', IND: 'india', PAK: 'pakistan', CHN: 'china', HKG: 'hong kong', TWN: 'taiwan',
  JPN: 'japan', KOR: 'south korea', SGP: 'singapore', MYS: 'malaysia', IDN: 'indonesia', PHL: 'philippines', THA: 'thailand',
  VNM: 'vietnam', BRA: 'brazil', MEX: 'mexico', ARG: 'argentina', CHL: 'chile', COL: 'colombia', PER: 'peru', ZAF: 'south africa',
  NGA: 'nigeria', KEN: 'kenya', MAR: 'morocco', CRI: 'costa rica', PRI: 'united states', CYP: 'cyprus', MLT: 'malta',
};

/**
 * Upper-case codes in a location, with how much each says about which country: a code shared by a
 * US state and a country leans US ("Valencia, CA") but a city can outvote it ("Toronto, CA",
 * "Bangalore, IN"); WA, SA and NT are also Australian states or territories ("Perth, WA").
 */
export const CODE_WEIGHTS: Record<string, Array<[country: string, weight: number]>> = (() => {
  const weights: Record<string, Array<[string, number]>> = {};
  const add = (code: string, country: string, weight: number) => {
    (weights[code] ??= []).push([country, weight]);
  };
  const usStates = ['AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'FL', 'GA', 'HI', 'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME', 'MD', 'MA',
    'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ', 'NM', 'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA', 'RI', 'SC', 'SD', 'TN', 'TX', 'UT',
    'VT', 'VA', 'WA', 'WV', 'WI', 'WY', 'DC', 'PR'];
  for (const code of usStates) add(code, 'united states', code in COUNTRY_BY_ISO2 || code === 'WA' ? 45 : 50);
  // Country codes weigh a little under spelled-out names ("PALO IT Australia"); see country.ts for position.
  for (const [code, country] of Object.entries(COUNTRY_BY_ISO2)) add(code, country, usStates.includes(code) ? 20 : 90);
  for (const [code, country] of Object.entries(COUNTRY_BY_ISO3)) add(code, country, 100);
  for (const code of ['ON', 'QC', 'BC', 'AB', 'MB', 'NS', 'NB', 'YT', 'NU']) add(code, 'canada', 50);
  for (const code of ['NSW', 'VIC', 'QLD', 'TAS']) add(code, 'australia', 50);
  add('PE', 'canada', 30);
  add('SK', 'canada', 30);
  add('NL', 'canada', 20);
  add('WA', 'australia', 20);
  add('SA', 'australia', 20);
  add('SA', 'saudi arabia', 20);
  add('NT', 'australia', 20);
  add('NT', 'canada', 20);
  return weights;
})();

/** Country and major city names in Chinese, Japanese or Korean script (matched on the raw text). */
export const COUNTRY_BY_CJK_NAME: Array<[name: string, country: string, weight: number]> = [
  ['中国', 'china', 100], ['中國', 'china', 100], ['中华人民共和国', 'china', 100], ['北京', 'china', 40], ['上海', 'china', 40],
  ['深圳', 'china', 40], ['广州', 'china', 40], ['廣州', 'china', 40], ['杭州', 'china', 40], ['成都', 'china', 40], ['南京', 'china', 40],
  ['苏州', 'china', 40], ['武汉', 'china', 40], ['台湾', 'taiwan', 100], ['台灣', 'taiwan', 100], ['臺灣', 'taiwan', 100],
  ['台北', 'taiwan', 40], ['臺北', 'taiwan', 40], ['新竹', 'taiwan', 40], ['台中', 'taiwan', 40], ['臺中', 'taiwan', 40],
  ['高雄', 'taiwan', 40], ['桃園', 'taiwan', 40], ['台南', 'taiwan', 40], ['臺南', 'taiwan', 40], ['香港', 'hong kong', 100],
  ['澳門', 'macau', 100], ['日本', 'japan', 100], ['東京', 'japan', 40], ['东京', 'japan', 40], ['大阪', 'japan', 40],
  ['韓国', 'south korea', 100], ['韩国', 'south korea', 100], ['한국', 'south korea', 100], ['대한민국', 'south korea', 100],
  ['서울', 'south korea', 40], ['越南', 'vietnam', 100], ['新加坡', 'singapore', 100], ['马来西亚', 'malaysia', 100],
  ['馬來西亞', 'malaysia', 100], ['泰国', 'thailand', 100], ['泰國', 'thailand', 100],
];
