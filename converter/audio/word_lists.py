"""How chapters are announced in every language, and its numbers. No window code in here.

The words in Arabic, Hindi, Hungarian and Korean were never compared with real audiobooks. chapter_words.py makes the lists
usable, also with the changes of the user.

Every language has its name, whether the number stands before or after the word, the words for every kind with commas between
them, and its numbers from 1 to 20 and then 30, 40 and so on, as "three" and as "third". A / stands between two ways
to say the same number. In Chinese, Japanese and Korean, N stands for the number, because it is inside the word.
"""

LISTS = {
    "en": {
        "name": "English", "order": "both",
        "words": {
            "chapter": "Chapter",
            "part": "Part, Book, Section, Story, Side story, Bonus story, Interlude",
            "prologue": "Prologue",
            "epilogue": "Epilogue",
            "interlude": "Interlude, Intermission",
            "foreword": "Foreword, Preface",
            "introduction": "Introduction",
            "afterword": "Afterword, Postscript",
            "thanks": "Acknowledgements, Acknowledgments",
            "note": "Author's note, A note from the author, Translator's note, A note from the translator, A note on "
                "the translation, About the author",
            "appendix": "Appendix, Glossary",
            "opening": "Opening credits",
            "closing": "End credits, Closing credits",
            "read_by": "read by, narrated by, performed by",
            "the_end": "The end",
            "other": "Dedication, Epigraph, Extra chapter, Bonus chapter, Final chapter, Final story, Side story, "
                "Bonus story, Auxiliary, Auxiliary chapter, Auxiliary story, Dramatis personae, Cast of "
                "characters",
        },
        "numbers": "one, two, three, four, five, six, seven, eight, nine, ten, eleven, twelve, thirteen, fourteen, "
            "fifteen, sixteen, seventeen, eighteen, nineteen, twenty, thirty, forty, fifty, sixty, seventy, "
            "eighty, ninety",
        "ordinals": "first, second, third, fourth, fifth, sixth, seventh, eighth, ninth, tenth, eleventh, twelfth, "
            "thirteenth, fourteenth, fifteenth, sixteenth, seventeenth, eighteenth, nineteenth, twentieth, "
            "thirtieth, fortieth, fiftieth, sixtieth, seventieth, eightieth, ninetieth",
    },
    "de": {
        "name": "German", "order": "both",
        "words": {
            "chapter": "Kapitel",
            "part": "Teil, Buch",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Zwischenspiel, Intermezzo",
            "foreword": "Vorwort, Geleitwort",
            "introduction": "Einleitung, Einführung",
            "afterword": "Nachwort",
            "thanks": "Danksagung",
            "note": "Anmerkung des Autors, Anmerkung der Autorin, Über den Autor",
            "appendix": "Anhang",
            "opening": "Vorspann",
            "closing": "Abspann",
            "read_by": "gelesen von, aufgenommen von",
            "the_end": "Ende",
        },
        "numbers": "eins, zwei, drei, vier, fünf, sechs, sieben, acht, neun, zehn, elf, zwölf, dreizehn, vierzehn, "
            "fünfzehn, sechzehn, siebzehn, achtzehn, neunzehn, zwanzig, dreißig, vierzig, fünfzig, sechzig, "
            "siebzig, achtzig, neunzig",
        "ordinals": "erste, zweite, dritte, vierte, fünfte, sechste, siebte/siebente, achte, neunte, zehnte, elfte, "
            "zwölfte, dreizehnte, vierzehnte, fünfzehnte, sechzehnte, siebzehnte, achtzehnte, neunzehnte, "
            "zwanzigste, dreißigste, vierzigste, fünfzigste, sechzigste, siebzigste, achtzigste, neunzigste",
    },
    "es": {
        "name": "Spanish", "order": "both",
        "words": {
            "chapter": "Capítulo",
            "part": "Parte, Libro",
            "prologue": "Prólogo",
            "epilogue": "Epílogo",
            "interlude": "Interludio",
            "foreword": "Prefacio",
            "introduction": "Introducción",
            "afterword": "Posfacio, Nota final",
            "thanks": "Agradecimientos",
            "note": "Nota del autor, Nota de la autora",
            "appendix": "Apéndice",
            "opening": "Créditos iniciales",
            "closing": "Créditos finales",
            "read_by": "narrado por, leído por, grabado por",
            "the_end": "Fin",
        },
        "numbers": "uno, dos, tres, cuatro, cinco, seis, siete, ocho, nueve, diez, once, doce, trece, catorce, quince, "
            "dieciséis, diecisiete, dieciocho, diecinueve, veinte, treinta, cuarenta, cincuenta, sesenta, "
            "setenta, ochenta, noventa",
        "ordinals": "primero/primera, segundo/segunda, tercero/tercera, cuarto/cuarta, quinto/quinta, sexto/sexta, "
            "séptimo/séptima, octavo/octava, noveno/novena, décimo/décima, decimoprimero/decimoprimera/undécimo, "
            "decimosegundo/decimosegunda/duodécimo, décimo tercero/décima tercera, décimo cuarto/décima cuarta, "
            "décimo quinto/décima quinta, décimo sexto/décima sexta, décimo séptimo/décima séptima, décimo "
            "octavo/décima octava, décimo noveno/décima novena, vigésimo/vigésima, trigésimo/trigésima, "
            "cuadragésimo/cuadragésima, quincuagésimo/quincuagésima, sexagésimo/sexagésima, "
            "septuagésimo/septuagésima, octogésimo/octogésima, nonagésimo/nonagésima",
    },
    "fr": {
        "name": "French", "order": "both",
        "words": {
            "chapter": "Chapitre",
            "part": "Partie, Livre, Tome",
            "prologue": "Prologue",
            "epilogue": "Épilogue",
            "interlude": "Interlude, Intermède",
            "foreword": "Préface, Avant-propos",
            "introduction": "Introduction",
            "afterword": "Postface",
            "thanks": "Remerciements",
            "note": "Note de l'auteur, Note de l'autrice",
            "appendix": "Annexe, Appendice",
            "opening": "Générique de début",
            "closing": "Générique de fin",
            "read_by": "lu par, enregistré par",
            "the_end": "Fin",
        },
        "numbers": "un, deux, trois, quatre, cinq, six, sept, huit, neuf, dix, onze, douze, treize, quatorze, quinze, "
            "seize, dix-sept, dix-huit, dix-neuf, vingt, trente, quarante, cinquante, soixante, soixante-dix, "
            "quatre-vingts, quatre-vingt-dix",
        "ordinals": "premier/première, deuxième/second/seconde, troisième, quatrième, cinquième, sixième, septième, "
            "huitième, neuvième, dixième, onzième, douzième, treizième, quatorzième, quinzième, seizième, "
            "dix-septième, dix-huitième, dix-neuvième, vingtième, trentième, quarantième, cinquantième, "
            "soixantième, soixante-dixième, quatre-vingtième, quatre-vingt-dixième",
    },
    "it": {
        "name": "Italian", "order": "both",
        "words": {
            "chapter": "Capitolo",
            "part": "Parte, Libro",
            "prologue": "Prologo",
            "epilogue": "Epilogo",
            "interlude": "Interludio, Intermezzo",
            "foreword": "Prefazione, Premessa, Avvertenza",
            "introduction": "Introduzione",
            "afterword": "Postfazione",
            "thanks": "Ringraziamenti",
            "note": "Nota dell'autore, Nota dell'autrice",
            "appendix": "Appendice",
            "opening": "Titoli di testa",
            "closing": "Titoli di coda",
            "read_by": "letto da, registrato da",
            "the_end": "Fine",
        },
        "numbers": "uno, due, tre, quattro, cinque, sei, sette, otto, nove, dieci, undici, dodici, tredici, quattordici, "
            "quindici, sedici, diciassette, diciotto, diciannove, venti, trenta, quaranta, cinquanta, sessanta, "
            "settanta, ottanta, novanta",
        "ordinals": "primo/prima, secondo/seconda, terzo/terza, quarto/quarta, quinto/quinta, sesto/sesta, "
            "settimo/settima, ottavo/ottava, nono/nona, decimo/decima, undicesimo/undicesima, "
            "dodicesimo/dodicesima, tredicesimo/tredicesima, quattordicesimo/quattordicesima, "
            "quindicesimo/quindicesima, sedicesimo/sedicesima, diciassettesimo/diciassettesima, "
            "diciottesimo/diciottesima, diciannovesimo/diciannovesima, ventesimo/ventesima, "
            "trentesimo/trentesima, quarantesimo/quarantesima, cinquantesimo/cinquantesima, "
            "sessantesimo/sessantesima, settantesimo/settantesima, ottantesimo/ottantesima, "
            "novantesimo/novantesima",
    },
    "nl": {
        "name": "Dutch", "order": "both",
        "words": {
            "chapter": "Hoofdstuk",
            "part": "Deel, Boek",
            "prologue": "Proloog",
            "epilogue": "Epiloog",
            "interlude": "Intermezzo, Tussenspel",
            "foreword": "Voorwoord",
            "introduction": "Inleiding",
            "afterword": "Nawoord",
            "thanks": "Dankwoord",
            "note": "Noot van de auteur, Over de auteur",
            "appendix": "Bijlage, Appendix",
            "closing": "Aftiteling",
            "read_by": "voorgelezen door, opname door",
            "the_end": "Einde",
        },
        "numbers": "één/een, twee, drie, vier, vijf, zes, zeven, acht, negen, tien, elf, twaalf, dertien, veertien, "
            "vijftien, zestien, zeventien, achttien, negentien, twintig, dertig, veertig, vijftig, zestig, "
            "zeventig, tachtig, negentig",
        "ordinals": "eerste, tweede, derde, vierde, vijfde, zesde, zevende, achtste, negende, tiende, elfde, twaalfde, "
            "dertiende, veertiende, vijftiende, zestiende, zeventiende, achttiende, negentiende, twintigste, "
            "dertigste, veertigste, vijftigste, zestigste, zeventigste, tachtigste, negentigste",
    },
    "pt": {
        "name": "Portuguese", "order": "both",
        "words": {
            "chapter": "Capítulo",
            "part": "Parte, Livro",
            "prologue": "Prólogo",
            "epilogue": "Epílogo",
            "interlude": "Interlúdio",
            "foreword": "Prefácio, Advertência",
            "introduction": "Introdução",
            "afterword": "Posfácio",
            "thanks": "Agradecimentos",
            "note": "Nota do autor, Nota da autora",
            "appendix": "Apêndice",
            "opening": "Créditos iniciais",
            "closing": "Créditos finais",
            "read_by": "narrado por, lido por, gravado por",
            "the_end": "Fim",
        },
        "numbers": "um, dois, três, quatro, cinco, seis, sete, oito, nove, dez, onze, doze, treze, catorze/quatorze, "
            "quinze, dezasseis/dezesseis, dezassete/dezessete, dezoito, dezanove/dezenove, vinte, trinta, "
            "quarenta, cinquenta, sessenta, setenta, oitenta, noventa",
        "ordinals": "primeiro/primeira, segundo/segunda, terceiro/terceira, quarto/quarta, quinto/quinta, sexto/sexta, "
            "sétimo/sétima, oitavo/oitava, nono/nona, décimo/décima, décimo primeiro/décima primeira, décimo "
            "segundo/décima segunda, décimo terceiro/décima terceira, décimo quarto/décima quarta, décimo "
            "quinto/décima quinta, décimo sexto/décima sexta, décimo sétimo/décima sétima, décimo oitavo/décima "
            "oitava, décimo nono/décima nona, vigésimo/vigésima, trigésimo/trigésima, quadragésimo/quadragésima, "
            "quinquagésimo/quinquagésima, sexagésimo/sexagésima, septuagésimo/septuagésima, "
            "octogésimo/octogésima, nonagésimo/nonagésima",
    },
    "pl": {
        "name": "Polish", "order": "both",
        "words": {
            "chapter": "Rozdział",
            "part": "Część, Księga, Tom",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Interludium, Intermedium",
            "foreword": "Przedmowa",
            "introduction": "Wstęp, Wprowadzenie",
            "afterword": "Posłowie",
            "thanks": "Podziękowania",
            "note": "Od autora, Od autorki, Nota od autora",
            "appendix": "Dodatek, Aneks",
            "read_by": "czyta",
            "the_end": "Koniec",
        },
        "numbers": "jeden, dwa, trzy, cztery, pięć, sześć, siedem, osiem, dziewięć, dziesięć, jedenaście, dwanaście, "
            "trzynaście, czternaście, piętnaście, szesnaście, siedemnaście, osiemnaście, dziewiętnaście, "
            "dwadzieścia, trzydzieści, czterdzieści, pięćdziesiąt, sześćdziesiąt, siedemdziesiąt, osiemdziesiąt, "
            "dziewięćdziesiąt",
        "ordinals": "pierwszy/pierwsza, drugi/druga, trzeci/trzecia, czwarty/czwarta, piąty/piąta, szósty/szósta, "
            "siódmy/siódma, ósmy/ósma, dziewiąty/dziewiąta, dziesiąty/dziesiąta, jedenasty/jedenasta, "
            "dwunasty/dwunasta, trzynasty/trzynasta, czternasty/czternasta, piętnasty/piętnasta, "
            "szesnasty/szesnasta, siedemnasty/siedemnasta, osiemnasty/osiemnasta, dziewiętnasty/dziewiętnasta, "
            "dwudziesty/dwudziesta, trzydziesty/trzydziesta, czterdziesty/czterdziesta, "
            "pięćdziesiąty/pięćdziesiąta, sześćdziesiąty/sześćdziesiąta, siedemdziesiąty/siedemdziesiąta, "
            "osiemdziesiąty/osiemdziesiąta, dziewięćdziesiąty/dziewięćdziesiąta",
    },
    "sv": {
        "name": "Swedish", "order": "both",
        "words": {
            "chapter": "Kapitel, Kapitlet",
            "part": "Del, Bok",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Mellanspel",
            "foreword": "Förord",
            "introduction": "Inledning, Introduktion",
            "afterword": "Efterord",
            "thanks": "Författarens tack",
            "note": "Författarens anmärkning",
            "appendix": "Bilaga, Appendix",
            "closing": "Eftertexter",
            "read_by": "uppläst av, inläst av",
            "the_end": "Slut, Slutet",
        },
        "numbers": "ett/en, två, tre, fyra, fem, sex, sju, åtta, nio, tio, elva, tolv, tretton, fjorton, femton, sexton, "
            "sjutton, arton, nitton, tjugo, trettio, fyrtio, femtio, sextio, sjuttio, åttio, nittio",
        "ordinals": "första, andra, tredje, fjärde, femte, sjätte, sjunde, åttonde, nionde, tionde, elfte, tolfte, "
            "trettonde, fjortonde, femtonde, sextonde, sjuttonde, artonde, nittonde, tjugonde, trettionde, "
            "fyrtionde, femtionde, sextionde, sjuttionde, åttionde, nittionde",
    },
    "no": {
        "name": "Norwegian", "order": "both",
        "words": {
            "chapter": "Kapittel, Kapitlet",
            "part": "Del, Bok",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Mellomspill",
            "foreword": "Forord",
            "introduction": "Innledning, Introduksjon",
            "afterword": "Etterord",
            "thanks": "Takk",
            "note": "Forfatterens merknad",
            "appendix": "Tillegg, Appendiks",
            "read_by": "lest av, innlest av",
            "the_end": "Slutt",
        },
        "numbers": "en/ett, to, tre, fire, fem, seks, syv/sju, åtte, ni, ti, elleve, tolv, tretten, fjorten, femten, "
            "seksten, sytten, atten, nitten, tjue/tyve, tretti/tredve, førti, femti, seksti, sytti, åtti, nitti",
        "ordinals": "første, andre, tredje, fjerde, femte, sjette, syvende, åttende, niende, tiende, ellevte, tolvte, "
            "trettende, fjortende, femtende, sekstende, syttende, attende, nittende, tjuende, trettiende, "
            "førtiende, femtiende, sekstiende, syttiende, åttiende, nittiende",
    },
    "da": {
        "name": "Danish", "order": "both",
        "words": {
            "chapter": "Kapitel, Kapitlet",
            "part": "Del, Bog",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Mellemspil",
            "foreword": "Forord",
            "introduction": "Indledning, Introduktion",
            "afterword": "Efterord, Efterskrift",
            "thanks": "Tak",
            "note": "Forfatterens note",
            "appendix": "Appendiks, Tillæg",
            "read_by": "oplæsning af, indlæst af",
            "the_end": "Slut",
        },
        "numbers": "et/en, to, tre, fire, fem, seks, syv, otte, ni, ti, elleve, tolv, tretten, fjorten, femten, seksten, "
            "sytten, atten, nitten, tyve, tredive, fyrre, halvtreds, treds/tres, halvfjerds, firs, halvfems",
        "ordinals": "første, anden, tredje, fjerde, femte, sjette, syvende, ottende, niende, tiende, ellevte, tolvte, "
            "trettende, fjortende, femtende, sekstende, syttende, attende, nittende, tyvende, tredivte, "
            "fyrretyvende, halvtredsindstyvende, tresindstyvende, halvfjerdsindstyvende, firsindstyvende, "
            "halvfemsindstyvende",
    },
    "fi": {
        "name": "Finnish", "order": "both",
        "words": {
            "chapter": "Luku",
            "part": "Osa, Kirja",
            "prologue": "Prologi",
            "epilogue": "Epilogi",
            "interlude": "Välisoitto",
            "foreword": "Esipuhe",
            "introduction": "Johdanto",
            "afterword": "Jälkisanat",
            "thanks": "Kiitokset",
            "note": "Kirjailijan huomautus",
            "appendix": "Liite",
            "read_by": "lukijana",
            "the_end": "Loppu",
        },
        "numbers": "yksi, kaksi, kolme, neljä, viisi, kuusi, seitsemän, kahdeksan, yhdeksän, kymmenen, yksitoista, "
            "kaksitoista, kolmetoista, neljätoista, viisitoista, kuusitoista, seitsemäntoista, kahdeksantoista, "
            "yhdeksäntoista, kaksikymmentä, kolmekymmentä, neljäkymmentä, viisikymmentä, kuusikymmentä, "
            "seitsemänkymmentä, kahdeksankymmentä, yhdeksänkymmentä",
        "ordinals": "ensimmäinen, toinen, kolmas, neljäs, viides, kuudes, seitsemäs, kahdeksas, yhdeksäs, kymmenes, "
            "yhdestoista, kahdestoista, kolmastoista, neljästoista, viidestoista, kuudestoista, seitsemästoista, "
            "kahdeksastoista, yhdeksästoista, kahdeskymmenes, kolmaskymmenes, neljäskymmenes, viideskymmenes, "
            "kuudeskymmenes, seitsemäskymmenes, kahdeksaskymmenes, yhdeksäskymmenes",
    },
    "ru": {
        "name": "Russian", "order": "both",
        "words": {
            "chapter": "Глава",
            "part": "Часть, Книга, Том",
            "prologue": "Пролог",
            "epilogue": "Эпилог",
            "interlude": "Интерлюдия, Интермедия",
            "foreword": "Предисловие",
            "introduction": "Введение, Вступление",
            "afterword": "Послесловие",
            "thanks": "Благодарности",
            "note": "От автора, Примечание автора",
            "appendix": "Приложение",
            "read_by": "читает, звукозапись сделана",
            "the_end": "Конец",
        },
        "numbers": "один, два, три, четыре, пять, шесть, семь, восемь, девять, десять, одиннадцать, двенадцать, "
            "тринадцать, четырнадцать, пятнадцать, шестнадцать, семнадцать, восемнадцать, девятнадцать, двадцать, "
            "тридцать, сорок, пятьдесят, шестьдесят, семьдесят, восемьдесят, девяносто",
        "ordinals": "первый/первая, второй/вторая, третий/третья, четвёртый/четвёртая, пятый/пятая, шестой/шестая, "
            "седьмой/седьмая, восьмой/восьмая, девятый/девятая, десятый/десятая, одиннадцатый/одиннадцатая, "
            "двенадцатый/двенадцатая, тринадцатый/тринадцатая, четырнадцатый/четырнадцатая, "
            "пятнадцатый/пятнадцатая, шестнадцатый/шестнадцатая, семнадцатый/семнадцатая, "
            "восемнадцатый/восемнадцатая, девятнадцатый/девятнадцатая, двадцатый/двадцатая, тридцатый/тридцатая, "
            "сороковой/сороковая, пятидесятый/пятидесятая, шестидесятый/шестидесятая, семидесятый/семидесятая, "
            "восьмидесятый/восьмидесятая, девяностый/девяностая",
    },
    "cs": {
        "name": "Czech", "order": "both",
        "words": {
            "chapter": "Kapitola",
            "part": "Část, Kniha, Díl",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Intermezzo, Mezihra",
            "foreword": "Předmluva",
            "introduction": "Úvod",
            "afterword": "Doslov",
            "thanks": "Poděkování",
            "note": "Poznámka autora, Poznámka autorky",
            "appendix": "Příloha, Dodatek",
            "read_by": "čte",
            "the_end": "Konec",
        },
        "numbers": "jedna/jeden/jedno, dva/dvě, tři, čtyři, pět, šest, sedm, osm, devět, deset, jedenáct, dvanáct, "
            "třináct, čtrnáct, patnáct, šestnáct, sedmnáct, osmnáct, devatenáct, dvacet, třicet, čtyřicet, "
            "padesát, šedesát, sedmdesát, osmdesát, devadesát",
        "ordinals": "první, druhá, třetí, čtvrtá, pátá, šestá, sedmá, osmá, devátá, desátá, jedenáctá, dvanáctá, "
            "třináctá, čtrnáctá, patnáctá, šestnáctá, sedmnáctá, osmnáctá, devatenáctá, dvacátá",
    },
    "ar": {
        "name": "Arabic", "order": "word first",
        "words": {
            "chapter": "الفصل",
            "part": "الجزء, الباب",
            "prologue": "تمهيد",
            "epilogue": "خاتمة",
            "interlude": "فاصل",
            "foreword": "تقديم",
            "introduction": "مقدمة",
            "thanks": "شكر وتقدير",
            "note": "ملاحظة المؤلف",
            "appendix": "ملحق",
            "the_end": "النهاية",
        },
        "numbers": "واحد, اثنان, ثلاثة, أربعة, خمسة, ستة, سبعة, ثمانية, تسعة, عشرة",
        "ordinals": "الأول, الثاني, الثالث, الرابع, الخامس, السادس, السابع, الثامن, التاسع, العاشر",
    },
    "zh": {
        "name": "Chinese", "order": "around",
        "words": {
            "chapter": "第N章, 第N回, 章节, 第N集",
            "part": "第N部, 第N卷",
            "prologue": "序章, 楔子, 引子",
            "epilogue": "尾声, 终章",
            "interlude": "间章, 幕间",
            "foreword": "前言, 序, 序言",
            "introduction": "引言, 导言",
            "afterword": "后记, 跋",
            "thanks": "致谢",
            "note": "作者的话",
            "appendix": "附录",
            "read_by": "朗读, 演播",
            "the_end": "完",
        },
        "numbers": "一, 二, 三, 四, 五, 六, 七, 八, 九, 十",
        "ordinals": "",
    },
    "ja": {
        "name": "Japanese", "order": "around",
        "words": {
            "chapter": "第N章, 章, 第N話",
            "part": "第N部, 第N巻",
            "prologue": "プロローグ, 序章",
            "epilogue": "エピローグ, 終章",
            "interlude": "幕間, 間章",
            "foreword": "はじめに, まえがき, 序文",
            "introduction": "序論",
            "afterword": "あとがき, 後書き",
            "thanks": "謝辞",
            "appendix": "付録",
            "read_by": "朗読, ナレーター",
            "the_end": "終わり",
        },
        "numbers": "一, 二, 三, 四, 五, 六, 七, 八, 九, 十",
        "ordinals": "",
    },
    "ko": {
        "name": "Korean", "order": "around",
        "words": {
            "chapter": "제N장, N장",
            "part": "제N부, N부, N권",
            "prologue": "프롤로그",
            "epilogue": "에필로그",
            "interlude": "막간",
            "foreword": "서문, 머리말, 들어가는 글",
            "introduction": "서론",
            "afterword": "후기, 맺음말",
            "thanks": "감사의 말",
            "note": "작가의 말",
            "appendix": "부록",
            "read_by": "낭독",
            "the_end": "끝",
        },
        "numbers": "일, 이, 삼, 사, 오, 육, 칠, 팔, 구, 십",
        "ordinals": "",
    },
    "tr": {
        "name": "Turkish", "order": "both",
        "words": {
            "chapter": "Bölüm",
            "part": "Kısım, Kitap",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "foreword": "Önsöz",
            "introduction": "Giriş",
            "afterword": "Sonsöz",
            "thanks": "Teşekkür",
            "note": "Yazarın notu",
            "appendix": "Ek",
            "read_by": "seslendiren",
            "the_end": "Son",
        },
        "numbers": "bir, iki, üç, dört, beş, altı, yedi, sekiz, dokuz, on, on bir/onbir, on iki/oniki, on üç/onüç, on "
            "dört/ondört, on beş/onbeş, on altı/onaltı, on yedi/onyedi, on sekiz/onsekiz, on dokuz/ondokuz, "
            "yirmi, otuz, kırk, elli, altmış, yetmiş, seksen, doksan",
        "ordinals": "birinci, ikinci, üçüncü, dördüncü, beşinci, altıncı, yedinci, sekizinci, dokuzuncu, onuncu, on "
            "birinci/onbirinci, on ikinci/onikinci, on üçüncü/onüçüncü, on dördüncü/ondördüncü, on "
            "beşinci/onbeşinci, on altıncı/onaltıncı, on yedinci/onyedinci, on sekizinci/onsekizinci, on "
            "dokuzuncu/ondokuzuncu, yirminci, otuzuncu, kırkıncı, ellinci, altmışıncı, yetmişinci, sekseninci, "
            "doksanıncı",
    },
    "uk": {
        "name": "Ukrainian", "order": "both",
        "words": {
            "chapter": "Розділ, Глава",
            "part": "Частина, Книга",
            "prologue": "Пролог",
            "epilogue": "Епілог",
            "interlude": "Інтерлюдія",
            "foreword": "Передмова",
            "introduction": "Вступ",
            "afterword": "Післямова",
            "thanks": "Подяки",
            "note": "Від автора",
            "appendix": "Додаток",
            "read_by": "читає, звукозапис зробив",
            "the_end": "Кінець",
        },
        "numbers": "один, два, три, чотири, п'ять, шість, сім, вісім, дев'ять, десять, одинадцять, дванадцять, "
            "тринадцять, чотирнадцять, п'ятнадцять, шістнадцять, сімнадцять, вісімнадцять, дев'ятнадцять, "
            "двадцять, тридцять, сорок, п'ятдесят, шістдесят, сімдесят, вісімдесят, дев'яносто",
        "ordinals": "перший/перша, другий/друга, третій/третя, четвертий/четверта, п'ятий/п'ята, шостий/шоста, "
            "сьомий/сьома, восьмий/восьма, дев'ятий/дев'ята, десятий/десята, одинадцятий/одинадцята, "
            "дванадцятий/дванадцята, тринадцятий/тринадцята, чотирнадцятий/чотирнадцята, "
            "п'ятнадцятий/п'ятнадцята, шістнадцятий/шістнадцята, сімнадцятий/сімнадцята, "
            "вісімнадцятий/вісімнадцята, дев'ятнадцятий/дев'ятнадцята, двадцятий/двадцята, тридцятий/тридцята, "
            "сороковий/сорокова, п'ятдесятий/п'ятдесята, шістдесятий/шістдесята, сімдесятий/сімдесята, "
            "вісімдесятий/вісімдесята, дев'яностий/дев'яноста",
    },
    "hu": {
        "name": "Hungarian", "order": "number first",
        "words": {
            "chapter": "Fejezet",
            "part": "Rész, Könyv",
            "prologue": "Prológus",
            "epilogue": "Epilógus",
            "interlude": "Közjáték",
            "foreword": "Előszó",
            "introduction": "Bevezetés, Bevezető",
            "afterword": "Utószó",
            "thanks": "Köszönetnyilvánítás",
            "note": "A szerző megjegyzése",
            "appendix": "Függelék",
            "read_by": "felolvassa",
            "the_end": "Vége",
        },
        "numbers": "egy, kettő/két, három, négy, öt, hat, hét, nyolc, kilenc, tíz, tizenegy, tizenkettő, tizenhárom, "
            "tizennégy, tizenöt, tizenhat, tizenhét, tizennyolc, tizenkilenc, húsz, harminc, negyven, ötven, "
            "hatvan, hetven, nyolcvan, kilencven",
        "ordinals": "első, második, harmadik, negyedik, ötödik, hatodik, hetedik, nyolcadik, kilencedik, tizedik, "
            "tizenegyedik, tizenkettedik, tizenharmadik, tizennegyedik, tizenötödik, tizenhatodik, tizenhetedik, "
            "tizennyolcadik, tizenkilencedik, huszadik, harmincadik, negyvenedik, ötvenedik, hatvanadik, "
            "hetvenedik, nyolcvanadik, kilencvenedik",
    },
    "ro": {
        "name": "Romanian", "order": "word first",
        "words": {
            "chapter": "Capitol, Capitolul",
            "part": "Partea, Cartea",
            "prologue": "Prolog",
            "epilogue": "Epilog",
            "interlude": "Interludiu",
            "foreword": "Prefață, Cuvânt înainte",
            "introduction": "Introducere",
            "afterword": "Postfață",
            "thanks": "Mulțumiri",
            "note": "Nota autorului",
            "appendix": "Anexă, Apendice",
            "read_by": "citit de, înregistrat de",
            "the_end": "Sfârșitul, Sfârșit",
        },
        "numbers": "unu, doi, trei, patru, cinci, șase, șapte, opt, nouă, zece, unsprezece, doisprezece, treisprezece, "
            "paisprezece, cincisprezece, șaisprezece, șaptesprezece, optsprezece, nouăsprezece, douăzeci, "
            "treizeci, patruzeci, cincizeci, șaizeci, șaptezeci, optzeci, nouăzeci",
        "ordinals": "primul/întâi, al doilea, al treilea, al patrulea, al cincilea, al șaselea, al șaptelea, al optlea, "
            "al nouălea, al zecelea, al unsprezecelea, al doisprezecelea, al treisprezecelea, al paisprezecelea, "
            "al cincisprezecelea, al șaisprezecelea, al șaptesprezecelea, al optsprezecelea, al nouăsprezecelea, "
            "al douăzecilea, al treizecilea, al patruzecilea, al cincizecilea, al șaizecilea, al șaptezecilea, al "
            "optzecilea, al nouăzecilea",
    },
    "el": {
        "name": "Greek", "order": "both",
        "words": {
            "chapter": "Κεφάλαιο",
            "part": "Μέρος, Βιβλίο",
            "prologue": "Πρόλογος",
            "epilogue": "Επίλογος",
            "interlude": "Ιντερλούδιο",
            "introduction": "Εισαγωγή",
            "afterword": "Επίμετρο",
            "thanks": "Ευχαριστίες",
            "note": "Σημείωμα του συγγραφέα",
            "appendix": "Παράρτημα",
            "read_by": "διαβάζει",
            "the_end": "Τέλος",
        },
        "numbers": "ένα, δύο, τρία, τέσσερα, πέντε, έξι, επτά/εφτά, οκτώ/οχτώ, εννέα/εννιά, δέκα, έντεκα, δώδεκα, "
            "δεκατρία, δεκατέσσερα, δεκαπέντε, δεκαέξι, δεκαεπτά, δεκαοκτώ, δεκαεννέα, είκοσι, "
            "τριάντα, σαράντα, πενήντα, εξήντα, εβδομήντα, ογδόντα, ενενήντα",
        "ordinals": "πρώτο, δεύτερο, τρίτο, τέταρτο, πέμπτο, έκτο, έβδομο, όγδοο, ένατο, δέκατο, ενδέκατο, δωδέκατο",
    },
    "hi": {
        "name": "Hindi", "order": "both",
        "words": {
            "chapter": "अध्याय",
            "part": "भाग, खंड",
            "prologue": "प्रस्तावना",
            "epilogue": "उपसंहार",
            "foreword": "भूमिका, प्राक्कथन",
            "introduction": "परिचय",
            "thanks": "आभार",
            "appendix": "परिशिष्ट",
            "the_end": "समाप्त",
        },
        "numbers": "एक, दो, तीन, चार, पाँच/पांच, छह, सात, आठ, नौ, दस",
        "ordinals": "पहला, दूसरा, तीसरा, चौथा, पाँचवाँ, छठा, सातवाँ, आठवाँ, नौवाँ, दसवाँ",
    },
}
