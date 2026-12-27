"""Words that tell the name of a person from the title of a book, for reading the names of files. No window code.

Both lists are far from complete, and they do not have to be: a first name says that a text is somebody's name, and a
word that titles are made of says that it is not. A text with neither can be both.
"""

# First names that are not a common word as well, so not Grace, Hope, Will or Mark.
GIVEN = frozenset("""
aaron adam adrian alan albert alex alexander alfred alice alison allan amanda amy andrea andreas andrew andy angela ann
anna anne annie anthony antoine anton antonio arthur ashley astrid audrey barbara beatrice ben benjamin bernard beth
betty bob bobby boris brad bradley bram brandon brenda brent brett brian bridget bruce bryan caleb cameron carl carla
carlos carmen carol caroline carolyn catherine cecilia charles charlie charlotte cheryl chloe chris christina christine
christopher claire clara clare claudia clive colin connor craig cynthia daan dan daniel danielle darren dave david
deborah debra denise dennis derek diana diane diego dieter dmitri dominic donald donna dorothy douglas duncan dustin
dylan edgar edith edward edwin eleanor elena elise eliza elizabeth ellen elliot emily emma eric erik erin ernest esther
ethan eugene eva evan evelyn felix femke fernando fiona florian frances francesca francisco francois frank franz fred
frederick freya fritz gabriel gail gareth gary gavin geoffrey george georgia gerald giovanni giulia giuseppe gloria
gordon graham greg gregory greta guillaume gunnar gwen hank hanna hannah hanne hans harold harper harriet harry harvey
heidi heike heinrich helen helmut henk henri henrik henry herbert hilary howard hugh hugo ian ilse imogen inge ingrid
irene isaac isabel isabella isla ivan jack jackie jacob jacqueline jacques jake james jamie jan jane janet janice jared
jason javier jean jeff jeffrey jennifer jenny jeremy jeroen jerry jesse jessica jill jim jimmy joan joanna joanne joe
joel johan johann johannes john johnny jon jonas jonathan joost jorge jose josef joseph josephine josh joshua joyce
juan judith judy julia julian julie julien justin karen karin karl kate katherine kathleen kathryn katie katja keith
kelly ken kenneth kevin kim kimberly kirsten klaus koen kurt kyle lars laura lauren laurence lawrence lea leah lee lena
leo leon leonard lewis liam lillian linda lisa liz lloyd logan lori lotte louis louise luc luca lucas lucia lucy luis
luke lukas lydia madeleine madeline maggie magnus malcolm manuel marc marcel marco marcus margaret margot maria marian
marie marieke marilyn mario marion marta martha martin martina marvin mary mathias matt matthew matthias maureen
maurice max maximilian megan melanie melissa meredith michael michel michelle miguel mikael mike mikhail miriam
mohammed molly monica monika muhammad nancy naomi natalie natasha nate nathan nathaniel neal neil nicholas nick nicolas
nicole niels nigel nikolai nils nina noah noel nora olaf ole olga oliver olivia olivier omar oscar otto owen pablo
pamela paolo patricia patrick paul paula pedro peggy peter petra phil philip philippe phoebe pierre piet pim polly
rachel rafael ralph randall randy raymond rebecca reginald renee richard rick riley rita rob robert roberto robin
roger roland ron ronald rory rosemary ross roy ruben rupert russell ruth ryan sabine sally sam samantha samuel sander
sandra sanne sara sarah scott sean sebastian sergei sergio seth shannon sharon sheila shirley sigrid simon sofia
sophia sophie stefan stella stephan stephanie stephen steve steven stuart susan suzanne sven sylvia tamara tanya
tatiana ted teresa terry tessa theo theodore theresa thijs thomas tim timothy tina tobias toby todd tom tommy tony
tracy travis trevor tristan tyler ursula valerie vanessa vera veronica vicky victoria vincent virginia vivian
vladimir walter warren wayne wendy wesley wilhelm william wolfgang wouter xavier yvonne zachary zoe
abbie abby abigail abner abram abu ada adah adelaide adele adolf adolphe adolphus agnes agustín alban alec aleksandr
alexandre alexis algernon alicia allen alphonse amelia anatole andre andré angelina anita arabella archibald arnold
asa augusta auguste augustin augustus austin barry bartolomé basil bayard benedict benito bernhard bertha bertrand
blanche bruno camille campbell carlo carroll caspar catharine cesare chester christoph clarence claude clayton
clemence clement clifford clyde conrad constance cornelia cornelius cyril cyrus dante dion dmitry dolores dora doris
dudley dwight eddie edmond edmund edna eduard eduardo effie elinor elisabeth ella elliott ellis elmer emerson emile
emilia emilie emilio emmanuel emmeline emmy emory enid enos enrique erich ernst ethel eugen eugène everett evgeny
fannie fanny ferdinand flavius florence forrest francis franklin françois frederic frederik fredrick friedrich
frédéric félix gabriela gabrielle gaius gaston genevieve georg georges georgette georgiana georgios georgy geraldine
gerard gertrude giacomo gilbert gladys glenn godfrey gottfried grenville guido gustav gustave gustavus gérard hamilton
harlan harrison hattie hector hedwig helena hendrik henriette herman hermann hester hilda hiram honoré horace horatio
hubert ida ignatius irving jakob jay jeanette jeanne jeannette jennie jessie joaquim johanna josiah josé joão jules
juliet julio justus katharine knut leandro leigh leonardo leonid leopold leopoldo leroy leslie lester lev lilian
lionel lizette lizzie lorenzo louisa lucius ludwig luigi luise luís lyman lyndon lynn mabel mae manfred mara marcellus
margery marguerite marianne mariano marjorie melvin morgan morris moses muriel ned nellie norman orville osborne oskar
oswald pauline percival percy pieter prosper publius quintus ramón randolph regina rené reuben ricardo rosa rosamund
rudolf rufus rutherford santiago sewell sidney stanley stanton susanna sydney talbot theodor thornton théodore
théophile tomás vance vasily vernon vicente victor viktor wallace walt wei wilbur wilfred wilfrid willard willem
willis winifred winston winthrop władysław zacharias ángel élisabeth émile étienne
""".split())

# What comes before a name, and counts like a first name.
BEFORE_A_NAME = frozenset("dr prof professor sir dame lord lady mr mrs ms miss captain capt rev st".split())

# Words inside a name that have no capital.
INSIDE_A_NAME = frozenset("van de der den von zu la le du di da dos del della ten ter af av al bin ibn na no".split())

# The first word of many titles, and never of a name.
ARTICLES = frozenset("the a an der die das ein eine de het een le la les un une el los las il lo i gli".split())

# Words that titles are made of.
COMMON = frozenset("""
about above abyss academy across adventure adventures after again against age ages air alive all alone along always
among ancient and angel angels another any apprentice are arrow art ash ashes assassin at autumn away back bad battle
be bear beast beasts beauty because before beginning behind bell bells below beneath beside between beyond big bird
birds birth bitter black blade blades blood blue boat body bone bones book books born boy boys brave bread bridge
bright broken brother brothers burning but by call captain case castle cat chaos chapter child children chronicles
circle city clock cloud clouds code cold collection colony come complete cost country court crime crimes crown cry
crystal curse cursed dance dark darkness daughter daughters dawn day days dead deal death debt deep demon demons
desert devil diary dog door doors down dragon dragons dream dreams dungeon dusk dust dying each eagle earth east edge
edition eight eleven emperor empire empress empty end ends enemies enemy eternal eternity even evening ever every
everything evil eye eyes face fall fallen falling false family far fast fate father fear feast field fields fight
final fire fires first fish five flame flames flight flood flower flowers for force forbidden forest forever forgotten
fortune found four fox free friend friends from frost frozen future galaxy game games garden gate gates ghost ghosts
gift girl girls glass god goddess gods gold golden good grave gray great green grey guard guardian guide guild half
hall hand hands harvest hate haunted he heart hearts heaven hell her here hero heroes hidden high hill hills his
history home honor honour horse hot hour hours house how hundred hunger hunt hunted hunting ice if in inn into iron
is island it its journey judgment just keeper key keys kill killer killing king kingdom kings kiss knife knight
knights lady lake lamp land lands last law laws left legacy legend legends lesson lessons letter letters level liar
lie lies life light lightning lights line lion little lives living lone long lord lords lost love low machine magic
man map market mask master me memory men midnight mile miles mind mirror money monster monsters moon more morning
most mother mountain mountains murder murders my mystery myth name names near never new next night nights nine no
noon north not nothing novel now ocean of off old on once one only or order other our out over own palace paradise
part past path peace people place plague planet play poison power price prince princess prison promise prophecy
queen queens quest quiet rain raven rebel rebellion red redemption republic return revenge revolution right ring
rise rising river road rock room rose rule rules run saga salt sand school science sea season seasons second secret
secrets serpent seven shadow shadows she shield ship ships short silence silent silver sin sins sister sisters six
sky slow small smoke snake snow so soldier some son song songs sons soul souls south space spell spirit spirits
spring star stars station steel still stone stones stories storm storms story stranger street summer sun sword
swords system tale tales ten than that their them then there these they thief thieves thing things third this those
thousand three throne through thunder tide tides tiger time to today together tomorrow tonight too tower town trade
traitor tree trees trial trilogy true truth twelve twice two under universe until up us valley very village void
volume wall walls war warrior wars was water wave waves way we west what when where whisper white who why wife wild
wind window winds wine winter witch witches with without wizard wolf wolves woman women wood woods word words world
worlds year years you young your zero
und im am mit für von nacht tag zeit welt haus et des du en dans sur pour del con por para y op zonder met voor
""".split())
