"""What the Prime Directive list builders read. Edit here; nothing else holds a list of pages.

Cody's design (2026-11-29/30): PD I is the ANALYTICAL mind (foundations: the mathematics has to be correct) and PD II the THINKING mind (meaning: the philosophy need not be correct); they are
kept as separate corpora and never merged. PD III is Ptolemy's War Corpus: the history of warfare and conquest, the COST of war, and what victims and survivors said. PD III is to be HUGE;
PD I and PD II are deliberately small (the caps below). Ptolemy is a librarian: no weapon-making manuals (DENY).
"""
import re

# ── PD III: Wikipedia list pages (page -> tag). Harvested for article titles (tables, else bullets). ──
PD3_LISTS = {
    "List of wars: before 1000": "ANCIENT", "List of wars: 1000–1499": "MEDIEVAL", "List of wars: 1500–1799": "EARLY_MODERN", "List of wars: 1800–1899": "NINETEENTH_CENTURY",
    "List of wars: 1900–1944": "WORLD_WARS", "List of wars: 1945–1989": "COLD_WAR", "List of wars: 1990–1999": "LATE_20C", "List of wars: 2000–2009": "21C",
    "List of wars: 2010–2019": "21C", "List of wars: 2020–present": "21C",
    "List of battles by casualties": "BATTLES", "List of sieges": "SIEGES", "List of genocides": "GENOCIDE", "List of ethnic cleansing campaigns": "ETHNIC_CLEANSING",
    "List of war crimes": "WAR_CRIMES", "List of famines": "FAMINE", "List of Nazi concentration camps": "CAMPS", "List of Gulag camps": "CAMPS", "List of military occupations": "OCCUPATION",
    "List of invasions": "INVASION", "List of revolutions and rebellions": "REBELLION", "List of non-international armed conflicts": "CIVIL_WAR", "List of largest empires": "EMPIRE_CONQUEST",
    "List of truth and reconciliation commissions": "REPAIR", "List of Holocaust memorials and museums": "REMEMBRANCE", "List of conflicts in Africa": "REGIONAL", "List of conflicts in Asia": "REGIONAL",
    "List of conflicts in Europe": "REGIONAL", "List of modern conflicts in the Middle East": "REGIONAL", "List of conflicts in North America": "REGIONAL", "List of conflicts in South America": "REGIONAL",
    # the COST of war: human (deaths, casualties, refugees, famine) and economic (spending, damage). A page that does not exist is recorded as an error, never guessed around.
    "List of wars by death toll": "COST", "List of wars and anthropogenic disasters by death toll": "COST", "List of refugee crises": "COST", "List of countries by military expenditures": "COST",
    "List of countries by number of military and paramilitary personnel": "COST", "World War II casualties": "COST", "World War I casualties": "COST", "Vietnam War casualties": "COST",
    "Korean War": "COST", "Casualties of the Iraq War": "COST", "Casualties of the war in Afghanistan (2001–2021)": "COST", "Cost of the Iraq War": "COST",
    "Military casualty": "COST", "Civilian casualties": "COST", "Collateral damage": "COST", "Displaced person": "COST", "War refugee": "COST", "Economic history of World War II": "COST",
    "Economic history of World War I": "COST", "War economy": "COST", "Military–industrial complex": "COST", "Post-traumatic stress disorder": "COST", "Shell shock": "COST", "Disabled veterans": "COST",
}
MASSACRE_INDEX = "Lists of massacres"          # its sub-lists "List of massacres in …" are added with the tag MASSACRE

# ── PD III: Wikipedia category trees (the big lever: tens of thousands of articles) ──
CATEGORY_ROOTS = ["Category:Massacres", "Category:Genocides", "Category:War crimes", "Category:Battles", "Category:Sieges", "Category:Wars", "Category:Famines",
                  "Category:Ethnic cleansing", "Category:Atrocities", "Category:Holocaust", "Category:Prisoners of war", "Category:Civilian casualties", "Category:Refugees",
                  "Category:Military occupation", "Category:Conquests", "Category:Concentration camps", "Category:Genocide studies", "Category:Crimes against humanity"]
CAT_EVENT = re.compile(r"(war|wars|battle|battles|siege|sieges|massacre|genocide|conflict|rebellion|revolt|invasion|conquest|crime|crimes|famine|atrocit|camp|camps|uprising|pogrom|campaign|crusade|"
                       r"occupation|bombing|killing|purge|terror|deportation|expulsion|cleansing|persecution|mutin|coup|raid|incident|slavery|execution|trial|tribunal|reprisal|holocaust|shoah|"
                       r"offensive|front|refugee|prisoner|military|violence|repression|ethnic|disaster|assassination|hostage|starvation|resistance|empire|casualt|survivor|testimony|memorial|"
                       r"concentration|extermination|slaughter|ambush|skirmish|blockade|mass)", re.I)
CAT_NOT = re.compile(r"(films?|novels?|video games?|songs?|albums?|fiction|television|games|stubs|maintenance|templates|redirects|disambiguation|wikipedia|commons|"
                     r"people from|births|deaths|living people|surnames|given names)", re.I)
TITLE_KEEP_CATS = re.compile(r"\b(wars?|battles?|sieges?|massacres?|genocides?|conflicts?|rebellions?|revolts?|invasions?|conquests?|crimes?|famines?|atrocit\w+|camps?|uprisings?|pogroms?|"
                             r"campaigns?|crusades?|occupations?|bombings?|killings?|purges?|terror\w*|deportations?|expulsions?|cleansing|persecutions?|mutinies|mutiny|coups?|raids?|incidents?|"
                             r"slavery|slave|executions?|trials?|tribunals?|reprisals?|holocaust|shoah|operations?|offensives?|treaties|armistices|ceasefires?|refugees?|prisoners?|military|violence|"
                             r"repression|ethnic|disasters?|assassinations?|hostage|starvation|resistance|empires?)\b", re.I)
TITLE_DROP_CATS = re.compile(r"\b(births|deaths|living people|ethnic groups)\b", re.I)

# ── PD I (the analytical mind) and PD II (the thinking mind): small on purpose ──
PD1_PAGES = ["List of mathematicians", "List of important publications in mathematics", "List of theorems", "List of unsolved problems in mathematics", "Timeline of mathematics", "List of physicists",
             "List of important publications in physics", "List of equations", "List of mathematical constants", "List of mathematical proofs", "List of types of proof", "History of mathematics",
             "List of Fields Medal winners", "List of Nobel laureates in Physics"]
PD2_PAGES = ["Outline of philosophy", "List of philosophers", "List of philosophy topics", "List of philosophical concepts", "List of philosophical literature", "Absurdism", "Theatre of the Absurd",
             "List of ethicists", "List of metaphysicians", "List of epistemologists", "List of philosophies", "List of Nobel laureates in Literature", "List of narrative techniques",
             "Philosophical fiction", "List of existentialists", "Existentialism"]
PD1_CAP = PD2_CAP = 1500

# ── Ptolemy is a librarian, not an armourer ──
DENY = re.compile(r"(how[ _-]to[ _-](make|build)|improvised[ _-](explosive|weapon)|bomb[ _-]making|weapon[ _-]manual|synthesis[ _-]of[ _-](nerve|chemical)|field[ _-]manual)", re.I)

PART_SIZE = 10000          # seeds per PD III .ptorrent (each part is one job: pause, resume and finish them separately)
