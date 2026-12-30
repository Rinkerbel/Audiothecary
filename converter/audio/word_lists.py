"""How chapters are announced in every language, and its numbers. No window code in here.

Only the English words were tried with many real audiobooks. Those in Arabic, Hindi, Hungarian and Korean were never compared
with one. Better words from who speaks a language are welcome. chapter_words.py makes the lists usable, also with the changes
of the user.

Every language has its name, whether the number stands before or after the word, the words for every kind with commas between
them, and its numbers from 1 to 20 and then 30, 40 and so on, as "three" and as "third". A / stands between two ways
to say the same number, or the same title. In Chinese, Japanese and Korean, N stands for the number, because it is inside the word.

"ending" is what is said when the story is over. In those, … stands for any words of the same sentence, such as the title. What
somebody in a story can easily say has no place there, such as "You heard …".
"""

LISTS = {
    "en": {
        "name": "English", "order": "both",
        "words": {
            "chapter": "Chapter",
            "part": "Part, Book, Section, Story",
            "other": "Prologue, Epilogue, Interlude, Intermission, Foreword, Preface, Introduction, Afterword, "
                "Postscript, Acknowledgements, Author's note/A note from the author, Translator's note/A note "
                "from the translator/A note on the translation, About the author, Appendix, Glossary, "
                "Dedication, Epigraph, Extra chapter/Bonus chapter, Final chapter, Final act, Final story, Side "
                "story, Bonus story, Auxiliary/Auxiliary chapter/Auxiliary story, Dramatis personae/Cast of "
                "characters",
            "opening": "Opening credits",
            "closing": "End credits, Closing credits",
            "ending": "The end, End of …/This is the end of …, This concludes …/That concludes …, Here ends …, This "
                "has been … production/This has been … presentation/This has been … recording/This has been … "
                "audiobook, You have been listening to …/You have just heard …, … hope you have enjoyed this "
                "…/… hope you enjoyed this …, This audiobook was …/This book was recorded …/This program was "
                "…/This recording is …, Copyright …/Text copyright …/Recording copyright …, Recorded by "
                "…/Recorded at …, Produced by …, Narrated by …",
            "read_by": "read by, narrated by, performed by",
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
            "other": "Prolog, Epilog, Zwischenspiel, Intermezzo, Vorwort, Geleitwort, Einleitung/Einführung, "
                "Nachwort, Danksagung, Anmerkung des Autors/Anmerkung der Autorin, Über den Autor/Über die "
                "Autorin, Anhang, Widmung, Glossar, Zwischenkapitel, Bonuskapitel/Zusatzkapitel, Letztes "
                "Kapitel, Letzter Akt, Letzte Geschichte, Nebengeschichte, Bonusgeschichte, Anmerkung des "
                "Übersetzers/Anmerkung der Übersetzerin, Personenverzeichnis",
            "opening": "Vorspann",
            "closing": "Abspann",
            "ending": "Ende, Ende von …, Das war das Hörbuch …, Sie hörten … von …/Sie haben … gehört, Gelesen von …, "
                "Aufgenommen von …, Eine Produktion von …",
            "read_by": "gelesen von, aufgenommen von",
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
            "other": "Prólogo, Epílogo, Interludio, Prefacio, Introducción, Posfacio, Nota final, Agradecimientos, "
                "Nota del autor/Nota de la autora, Apéndice, Intermedio, Dedicatoria, Epígrafe, Glosario, "
                "Capítulo extra/Capítulo adicional, Capítulo final/Último capítulo, Acto final, Historia final, "
                "Historia paralela, Historia extra, Nota del traductor/Nota de la traductora, Sobre el "
                "autor/Sobre la autora, Lista de personajes",
            "opening": "Créditos iniciales",
            "closing": "Créditos finales",
            "ending": "Fin, Fin de …, Acaba de escuchar …/Acabas de escuchar …, Narrado por …/Leído por …, Grabado "
                "por …, Una producción de …",
            "read_by": "narrado por, leído por, grabado por",
        },
        "numbers": "uno, dos, tres, cuatro, cinco, seis, siete, ocho, nueve, diez, once, doce, trece, catorce, quince, "
            "dieciséis, diecisiete, dieciocho, diecinueve, veinte, treinta, cuarenta, cincuenta, sesenta, "
            "setenta, ochenta, noventa",
        "ordinals": "primero/primera/primer, segundo/segunda, tercero/tercera/tercer, cuarto/cuarta, quinto/quinta, "
            "sexto/sexta, séptimo/séptima, octavo/octava, noveno/novena, décimo/décima, "
            "decimoprimero/decimoprimera/undécimo/decimoprimer, decimosegundo/decimosegunda/duodécimo, décimo "
            "tercero/décima tercera/decimotercero/decimotercera/decimotercer, décimo cuarto/décima "
            "cuarta/decimocuarto/decimocuarta, décimo quinto/décima quinta/decimoquinto/decimoquinta, décimo "
            "sexto/décima sexta/decimosexto/decimosexta, décimo séptimo/décima "
            "séptima/decimoséptimo/decimoséptima, décimo octavo/décima octava/decimoctavo/decimoctava, décimo "
            "noveno/décima novena/decimonoveno/decimonovena, vigésimo/vigésima, trigésimo/trigésima, "
            "cuadragésimo/cuadragésima, quincuagésimo/quincuagésima, sexagésimo/sexagésima, "
            "septuagésimo/septuagésima, octogésimo/octogésima, nonagésimo/nonagésima",
    },
    "fr": {
        "name": "French", "order": "both",
        "words": {
            "chapter": "Chapitre",
            "part": "Partie, Livre, Tome",
            "other": "Prologue, Épilogue, Interlude, Intermède, Préface, Avant-propos, Introduction, Postface, "
                "Remerciements, Note de l'auteur/Note de l'autrice, Annexe/Appendice, Entracte, Dédicace, "
                "Épigraphe, Glossaire, Chapitre bonus, Chapitre final/Dernier chapitre, Acte final/Dernier "
                "acte, Histoire parallèle, Histoire bonus, Note du traducteur/Note de la traductrice, À propos "
                "de l'auteur/À propos de l'autrice, Liste des personnages",
            "opening": "Générique de début",
            "closing": "Générique de fin",
            "ending": "Fin, Fin de …, Vous avez écouté …/Vous venez d'écouter …, Lu par …, Enregistré par …, Une "
                "production de …",
            "read_by": "lu par, enregistré par",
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
            "other": "Prologo, Epilogo, Interludio, Intermezzo, Prefazione, Premessa, Avvertenza, Introduzione, "
                "Postfazione, Ringraziamenti, Nota dell'autore/Nota dell'autrice, Appendice, Dedica, Epigrafe, "
                "Glossario, Capitolo extra/Capitolo bonus, Capitolo finale/Ultimo capitolo, Atto finale/Ultimo "
                "atto, Storia finale, Storia parallela, Storia extra, Nota del traduttore/Nota della "
                "traduttrice, Sull'autore/Sull'autrice, Elenco dei personaggi",
            "opening": "Titoli di testa",
            "closing": "Titoli di coda",
            "ending": "Fine, Fine di …, Avete ascoltato … letto da …/Hai ascoltato … letto da …, Letto da …, "
                "Registrato da …, Una produzione di …",
            "read_by": "letto da, registrato da",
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
            "other": "Proloog, Epiloog, Intermezzo, Tussenspel, Voorwoord, Inleiding, Nawoord, Dankwoord, Noot van "
                "de auteur, Over de auteur/Over de schrijver, Bijlage/Appendix, Slotwoord, Opdracht, "
                "Woordenlijst/Verklarende woordenlijst, Tussenhoofdstuk, Extra hoofdstuk/Bonushoofdstuk, "
                "Laatste hoofdstuk, Laatste akte/Slotakte, Laatste verhaal, Nevenverhaal/Zijverhaal, "
                "Bonusverhaal, Noot van de vertaler, Lijst van personages",
            "closing": "Aftiteling",
            "ending": "Einde, Einde van …, Dit was het luisterboek …/Dit was het boek …, U luisterde naar …/Je "
                "luisterde naar …/U heeft geluisterd naar …/Je hebt geluisterd naar …, Voorgelezen door …, Een "
                "productie van …",
            "read_by": "voorgelezen door, opname door",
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
            "other": "Prólogo, Epílogo, Interlúdio, Prefácio, Advertência, Introdução, Posfácio, Agradecimentos, "
                "Nota do autor/Nota da autora, Apêndice, Dedicatória, Epígrafe, Glossário, Capítulo "
                "extra/Capítulo bônus, Capítulo final/Último capítulo, Ato final/Último ato, História final, "
                "História paralela, História extra, Nota do tradutor/Nota da tradutora, Sobre o autor/Sobre a "
                "autora, Lista de personagens",
            "opening": "Créditos iniciais",
            "closing": "Créditos finais",
            "ending": "Fim, Fim de …, Você acabou de ouvir …/Acabou de ouvir …, Narrado por …/Lido por …, Gravado por "
                "…, Uma produção de …",
            "read_by": "narrado por, lido por, gravado por",
        },
        "numbers": "um, dois, três, quatro, cinco, seis, sete, oito, nove, dez, onze, doze, treze, catorze/quatorze, "
            "quinze, dezasseis/dezesseis, dezassete/dezessete, dezoito, dezanove/dezenove, vinte, trinta, "
            "quarenta, cinquenta, sessenta, setenta, oitenta, noventa",
        "ordinals": "primeiro/primeira, segundo/segunda, terceiro/terceira, quarto/quarta, quinto/quinta, sexto/sexta, "
            "sétimo/sétima, oitavo/oitava, nono/nona, décimo/décima, décimo primeiro/décima "
            "primeira/undécimo/undécima, décimo segundo/décima segunda/duodécimo/duodécima, décimo "
            "terceiro/décima terceira, décimo quarto/décima quarta, décimo quinto/décima quinta, décimo "
            "sexto/décima sexta, décimo sétimo/décima sétima, décimo oitavo/décima oitava, décimo nono/décima "
            "nona, vigésimo/vigésima, trigésimo/trigésima, quadragésimo/quadragésima, "
            "quinquagésimo/quinquagésima, sexagésimo/sexagésima, septuagésimo/septuagésima, "
            "octogésimo/octogésima, nonagésimo/nonagésima",
    },
    "pl": {
        "name": "Polish", "order": "both",
        "words": {
            "chapter": "Rozdział",
            "part": "Część, Księga, Tom",
            "other": "Prolog, Epilog, Interludium/Intermedium, Przedmowa, Wstęp/Wprowadzenie, Posłowie, "
                "Podziękowania, Od autora/Od autorki/Nota od autora, Dodatek/Aneks, Dedykacja, "
                "Słowniczek/Glosariusz, Rozdział dodatkowy/Rozdział bonusowy, Ostatni rozdział, Ostatni akt/Akt "
                "końcowy, Historia poboczna, Opowiadanie dodatkowe, Od tłumacza/Od tłumaczki, O autorze/O "
                "autorce, Spis postaci",
            "ending": "Koniec, Koniec książki/Koniec książki …, Wysłuchali Państwo …, Książkę czytał …/Książkę "
                "czytała …",
            "read_by": "czyta",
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
            "chapter": "Kapitel/Kapitlet",
            "part": "Del, Bok",
            "other": "Prolog, Epilog, Mellanspel, Förord, Inledning/Introduktion, Efterord, Författarens tack, "
                "Författarens anmärkning, Bilaga/Appendix, Dedikation, Ordlista, Extrakapitel/Bonuskapitel, "
                "Sista kapitlet, Sista akten, Sidoberättelse, Bonusberättelse, Översättarens anmärkning, Om "
                "författaren, Personförteckning",
            "closing": "Eftertexter",
            "ending": "Slut/Slutet, Slut på …, Du har lyssnat på …/Ni har lyssnat på …, Uppläst av …/Inläst av …, En "
                "produktion av …",
            "read_by": "uppläst av, inläst av",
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
            "chapter": "Kapittel/Kapitlet",
            "part": "Del, Bok",
            "other": "Prolog, Epilog, Mellomspill, Forord, Innledning/Introduksjon, Etterord, Takk, Forfatterens "
                "merknad, Tillegg/Appendiks, Dedikasjon, Ordliste, Ekstrakapittel/Bonuskapittel, Siste "
                "kapittel, Siste akt, Sidehistorie, Bonushistorie, Oversetterens merknad, Om forfatteren, "
                "Personoversikt",
            "ending": "Slutt, Slutt på …, Du har lyttet til …/Du har hørt … lest av …, Lest av …/Innlest av …, En "
                "produksjon av …",
            "read_by": "lest av, innlest av",
        },
        "numbers": "en/ett, to, tre, fire, fem, seks, syv/sju, åtte, ni, ti, elleve, tolv, tretten, fjorten, femten, "
            "seksten, sytten, atten, nitten, tjue/tyve, tretti/tredve, førti, femti, seksti, sytti, åtti, nitti",
        "ordinals": "første, andre, tredje, fjerde, femte, sjette, syvende/sjuende, åttende, niende, tiende, ellevte, "
            "tolvte, trettende, fjortende, femtende, sekstende, syttende, attende, nittende, tjuende/tyvende, "
            "trettiende/tredevte, førtiende, femtiende, sekstiende, syttiende, åttiende, nittiende",
    },
    "da": {
        "name": "Danish", "order": "both",
        "words": {
            "chapter": "Kapitel/Kapitlet",
            "part": "Del, Bog",
            "other": "Prolog, Epilog, Mellemspil, Forord, Indledning/Introduktion, Efterord/Efterskrift, Tak, "
                "Forfatterens note, Appendiks/Tillæg, Dedikation, Ordliste, Ekstrakapitel/Bonuskapitel, Sidste "
                "kapitel, Sidste akt, Sidehistorie, Bonushistorie, Oversætterens note, Om forfatteren, "
                "Personliste",
            "ending": "Slut, Slut på …, Du har lyttet til …/Du har hørt … læst af …, Indlæst af …, En produktion af …",
            "read_by": "oplæsning af, indlæst af",
        },
        "numbers": "et/en, to, tre, fire, fem, seks, syv, otte, ni, ti, elleve, tolv, tretten, fjorten, femten, seksten, "
            "sytten, atten, nitten, tyve, tredive, fyrre, halvtreds, treds/tres, halvfjerds, firs, halvfems",
        "ordinals": "første, anden/andet, tredje, fjerde, femte, sjette, syvende, ottende, niende, tiende, ellevte, "
            "tolvte, trettende, fjortende, femtende, sekstende, syttende, attende, nittende, tyvende, tredivte, "
            "fyrretyvende/fyrrende, halvtredsindstyvende, tresindstyvende, halvfjerdsindstyvende, "
            "firsindstyvende, halvfemsindstyvende",
    },
    "fi": {
        "name": "Finnish", "order": "both",
        "words": {
            "chapter": "Luku",
            "part": "Osa, Kirja",
            "other": "Prologi, Epilogi, Välisoitto, Esipuhe, Johdanto, Jälkisanat, Kiitokset, Kirjailijan huomautus, "
                "Liite, Omistuskirjoitus, Sanasto, Lisäluku/Bonusluku, Viimeinen luku, Viimeinen näytös, "
                "Sivutarina, Bonustarina, Kääntäjän huomautus, Tietoa kirjailijasta, Henkilöluettelo",
            "ending": "Loppu, Kuuntelit teoksen …/Olet kuunnellut teoksen …, Lukijana …",
            "read_by": "lukijana",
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
            "other": "Пролог, Эпилог, Интерлюдия/Интермедия, Предисловие, Введение/Вступление, Послесловие, "
                "Благодарности, От автора/Примечание автора, Приложение, Посвящение, Эпиграф, Глоссарий/Словарь "
                "терминов, Дополнительная глава/Бонусная глава, Последняя глава/Финальная глава, Последний "
                "акт/Финальный акт, Побочная история, Бонусная история, От переводчика/Примечание переводчика, "
                "Об авторе, Действующие лица",
            "ending": "Конец, Конец книги/Конец книги …, Вы слушали …/Вы прослушали …, Книгу читал …/Книгу читала …, "
                "Запись произведена …",
            "read_by": "читает, звукозапись сделана",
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
            "other": "Prolog, Epilog, Intermezzo, Mezihra, Předmluva, Úvod, Doslov, Poděkování, Poznámka "
                "autora/Poznámka autorky, Příloha/Dodatek, Věnování, Glosář/Slovníček pojmů, Bonusová kapitola, "
                "Poslední kapitola/Závěrečná kapitola, Poslední dějství/Závěrečné dějství, Vedlejší příběh, "
                "Bonusový příběh, Poznámka překladatele/Poznámka překladatelky, O autorovi/O autorce, Seznam "
                "postav",
            "ending": "Konec, Konec knihy/Konec knihy …, Poslouchali jste …/Vyslechli jste …, Knihu četl …/Knihu "
                "četla …",
            "read_by": "čte",
        },
        "numbers": "jedna/jeden/jedno, dva/dvě, tři, čtyři, pět, šest, sedm, osm, devět, deset, jedenáct, dvanáct, "
            "třináct, čtrnáct, patnáct, šestnáct, sedmnáct, osmnáct, devatenáct, dvacet, třicet, čtyřicet, "
            "padesát, šedesát, sedmdesát, osmdesát, devadesát",
        "ordinals": "první, druhá/druhý, třetí, čtvrtá/čtvrtý, pátá/pátý, šestá/šestý, sedmá/sedmý, osmá/osmý, "
            "devátá/devátý, desátá/desátý, jedenáctá/jedenáctý, dvanáctá/dvanáctý, třináctá/třináctý, "
            "čtrnáctá/čtrnáctý, patnáctá/patnáctý, šestnáctá/šestnáctý, sedmnáctá/sedmnáctý, osmnáctá/osmnáctý, "
            "devatenáctá/devatenáctý, dvacátá/dvacátý, třicátá/třicátý, čtyřicátá/čtyřicátý, padesátá/padesátý, "
            "šedesátá/šedesátý, sedmdesátá/sedmdesátý, osmdesátá/osmdesátý, devadesátá/devadesátý",
    },
    "ar": {
        "name": "Arabic", "order": "word first",
        "words": {
            "chapter": "الفصل",
            "part": "الجزء, الباب",
            "other": "تمهيد, خاتمة, فاصل, تقديم, مقدمة, شكر وتقدير, ملاحظة المؤلف/كلمة المؤلف, ملحق, إهداء, مسرد "
                "المصطلحات, فصل إضافي, الفصل الأخير, المشهد الأخير, قصة جانبية, ملاحظة المترجم, عن المؤلف",
            "ending": "النهاية, نهاية الكتاب, استمعتم إلى …",
        },
        "numbers": "واحد, اثنان, ثلاثة, أربعة, خمسة, ستة, سبعة, ثمانية, تسعة, عشرة, أحد عشر, اثنا عشر, ثلاثة عشر, أربعة "
            "عشر, خمسة عشر, ستة عشر, سبعة عشر, ثمانية عشر, تسعة عشر, عشرون/عشرين, ثلاثون/ثلاثين, أربعون/أربعين, "
            "خمسون/خمسين, ستون/ستين, سبعون/سبعين, ثمانون/ثمانين, تسعون/تسعين",
        "ordinals": "الأول, الثاني, الثالث, الرابع, الخامس, السادس, السابع, الثامن, التاسع, العاشر, الحادي عشر, الثاني "
            "عشر, الثالث عشر, الرابع عشر, الخامس عشر, السادس عشر, السابع عشر, الثامن عشر, التاسع عشر, "
            "العشرون/العشرين, الثلاثون/الثلاثين, الأربعون/الأربعين, الخمسون/الخمسين, الستون/الستين, "
            "السبعون/السبعين, الثمانون/الثمانين, التسعون/التسعين",
    },
    "zh": {
        "name": "Chinese", "order": "around",
        "words": {
            "chapter": "第N章, 第N回, 章节, 第N集",
            "part": "第N部, 第N卷",
            "other": "序章, 楔子, 引子, 尾声, 终章, 间章, 幕间, 前言, 序/序言, 引言, 导言, 后记, 跋, 致谢, 作者的话, 附录, 献词, 番外/番外篇, 外传, 特别篇, "
                "最终章/最后一章, 终幕/最终幕, 后日谈, 译后记/译者的话, 关于作者, 人物介绍/人物表, 词汇表",
            "ending": "完, 全书完/全文完/本书完, 您刚才收听的是…, 本书由…",
            "read_by": "朗读, 演播",
        },
        "numbers": "一, 二, 三, 四, 五, 六, 七, 八, 九, 十",
        "ordinals": "",
    },
    "ja": {
        "name": "Japanese", "order": "around",
        "words": {
            "chapter": "第N章, 章, 第N話",
            "part": "第N部, 第N巻",
            "other": "プロローグ, 序章, エピローグ, 終章, 幕間, 間章, はじめに, まえがき, 序文, 序論, あとがき/後書き, 謝辞, 付録, インタールード, 献辞, エピグラフ, 用語集, "
                "番外編, 外伝, 特別編, 最終章, 最終話, 終幕/最終幕, 後日談, 作者の言葉/作者あとがき, 訳者あとがき, 著者について, 登場人物",
            "ending": "終わり, 朗読は…, お聴きいただいたのは…",
            "read_by": "朗読, ナレーター",
        },
        "numbers": "一, 二, 三, 四, 五, 六, 七, 八, 九, 十",
        "ordinals": "",
    },
    "ko": {
        "name": "Korean", "order": "around",
        "words": {
            "chapter": "제N장/N장",
            "part": "제N부/N부, N권",
            "other": "프롤로그, 에필로그, 막간, 서문/머리말/들어가는 글, 서론, 후기, 맺음말, 감사의 말, 작가의 말/작가 후기, 부록, 인터루드, 헌사, 용어집, 외전, 번외편, "
                "특별편, 최종장/마지막 장, 종막, 후일담, 옮긴이의 말/역자 후기, 등장인물",
            "ending": "끝, 지금까지 … 들으셨습니다",
            "read_by": "낭독",
        },
        "numbers": "일, 이, 삼, 사, 오, 육, 칠, 팔, 구, 십",
        "ordinals": "",
    },
    "tr": {
        "name": "Turkish", "order": "both",
        "words": {
            "chapter": "Bölüm",
            "part": "Kısım, Kitap",
            "other": "Prolog, Epilog, Önsöz, Giriş, Sonsöz, Teşekkür, Yazarın notu, Ek, Ara söz/Ara bölüm, İthaf, "
                "Sözlükçe, Ek bölüm/Bonus bölüm, Son bölüm/Final bölümü, Son perde, Yan hikâye, Bonus hikâye, "
                "Çevirmenin notu, Yazar hakkında, Karakter listesi",
            "ending": "Son, Kitabın sonu, … dinlediniz",
            "read_by": "seslendiren",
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
            "other": "Пролог, Епілог, Інтерлюдія, Передмова, Вступ, Післямова, Подяки, Від автора, Додаток, "
                "Присвята, Епіграф, Глосарій, Додатковий розділ/Бонусний розділ, Останній розділ, Останній "
                "акт/Фінальний акт, Побічна історія, Бонусна історія, Від перекладача/Примітка перекладача, Про "
                "автора, Дійові особи",
            "ending": "Кінець, Кінець книги/Кінець книги …, Ви слухали …/Ви прослухали …, Книгу читав …/Книгу читала "
                "…",
            "read_by": "читає, звукозапис зробив",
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
            "other": "Prológus, Epilógus, Közjáték, Előszó, Bevezetés/Bevezető, Utószó, Köszönetnyilvánítás, A "
                "szerző megjegyzése, Függelék, Ajánlás, Szójegyzék, Bónusz fejezet, Utolsó fejezet/Záró "
                "fejezet, Utolsó felvonás/Záró felvonás, Melléktörténet, Bónusz történet, A fordító "
                "megjegyzése/A fordító jegyzete, A szerzőről, Szereplők listája",
            "ending": "Vége, A könyv vége, Önök … hallották",
            "read_by": "felolvassa",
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
            "chapter": "Capitol/Capitolul",
            "part": "Partea, Cartea",
            "other": "Prolog, Epilog, Interludiu, Prefață, Cuvânt înainte, Introducere, Postfață, Mulțumiri, Nota "
                "autorului, Anexă/Apendice, Dedicație, Epigraf, Glosar, Capitol bonus, Capitolul final/Ultimul "
                "capitol, Actul final/Ultimul act, Poveste secundară, Poveste bonus, Nota traducătorului, "
                "Despre autor, Lista personajelor",
            "ending": "Sfârșitul/Sfârșit, Sfârșitul cărții, Ați ascultat …",
            "read_by": "citit de, înregistrat de",
        },
        "numbers": "unu, doi/două, trei, patru, cinci, șase, șapte, opt, nouă, zece, unsprezece, "
            "doisprezece/douăsprezece, treisprezece, paisprezece, cincisprezece, șaisprezece, șaptesprezece, "
            "optsprezece, nouăsprezece, douăzeci, treizeci, patruzeci, cincizeci, șaizeci, șaptezeci, optzeci, "
            "nouăzeci",
        "ordinals": "primul/întâi/prima, al doilea/a doua, al treilea/a treia, al patrulea/a patra, al cincilea/a cincea, "
            "al șaselea/a șasea, al șaptelea/a șaptea, al optulea/a opta, al nouălea/a noua, al zecelea/a zecea, "
            "al unsprezecelea/a unsprezecea, al doisprezecelea/a douăsprezecea, al treisprezecelea/a "
            "treisprezecea, al paisprezecelea/a paisprezecea, al cincisprezecelea/a cincisprezecea, al "
            "șaisprezecelea/a șaisprezecea, al șaptesprezecelea/a șaptesprezecea, al optsprezecelea/a "
            "optsprezecea, al nouăsprezecelea/a nouăsprezecea, al douăzecilea/a douăzecea, al "
            "treizecilea/a treizecea, al patruzecilea/a patruzecea, al cincizecilea/a cincizecea, al șaizecilea/a "
            "șaizecea, al șaptezecilea/a șaptezecea, al optzecilea/a optzecea, al nouăzecilea/a nouăzecea",
    },
    "el": {
        "name": "Greek", "order": "both",
        "words": {
            "chapter": "Κεφάλαιο",
            "part": "Μέρος, Βιβλίο",
            "other": "Πρόλογος, Επίλογος, Ιντερλούδιο, Εισαγωγή, Επίμετρο, Ευχαριστίες, Σημείωμα του "
                "συγγραφέα/Σημείωμα της συγγραφέως, Παράρτημα, Αφιέρωση, Γλωσσάρι, Επιπλέον κεφάλαιο, Τελευταίο "
                "κεφάλαιο, Τελική πράξη/Τελευταία πράξη, Παράλληλη ιστορία, Σημείωμα του μεταφραστή, Σχετικά με "
                "τον συγγραφέα, Πρόσωπα του έργου",
            "ending": "Τέλος, Τέλος του βιβλίου, Ακούσατε το βιβλίο …",
            "read_by": "διαβάζει",
        },
        "numbers": "ένα, δύο, τρία, τέσσερα, πέντε, έξι, επτά/εφτά, οκτώ/οχτώ, εννέα/εννιά, δέκα, έντεκα, δώδεκα, "
            "δεκατρία, δεκατέσσερα, δεκαπέντε, δεκαέξι, δεκαεπτά/δεκαεφτά, δεκαοκτώ/δεκαοχτώ, "
            "δεκαεννέα/δεκαεννιά, είκοσι, τριάντα, σαράντα, πενήντα, εξήντα, εβδομήντα, ογδόντα, ενενήντα",
        "ordinals": "πρώτο, δεύτερο, τρίτο, τέταρτο, πέμπτο, έκτο, έβδομο, όγδοο, ένατο, δέκατο, ενδέκατο, δωδέκατο, "
            "δέκατο τρίτο, δέκατο τέταρτο, δέκατο πέμπτο, δέκατο έκτο, δέκατο έβδομο, δέκατο όγδοο, δέκατο ένατο, "
            "εικοστό, τριακοστό, τεσσαρακοστό, πεντηκοστό, εξηκοστό, εβδομηκοστό, ογδοηκοστό, ενενηκοστό",
    },
    "hi": {
        "name": "Hindi", "order": "both",
        "words": {
            "chapter": "अध्याय",
            "part": "भाग, खंड",
            "other": "प्रस्तावना, उपसंहार, भूमिका, प्राक्कथन, परिचय, आभार, परिशिष्ट, समर्पण, शब्दावली, अतिरिक्त "
                "अध्याय, अंतिम अध्याय, अंतिम अंक, उपकथा, लेखक की ओर से/लेखक का नोट, लेखक के बारे में, अनुवादक "
                "की ओर से, पात्र परिचय",
            "ending": "समाप्त, पुस्तक समाप्त, आप सुन रहे थे …",
        },
        "numbers": "एक, दो, तीन, चार, पाँच/पांच, छह/छः, सात, आठ, नौ, दस, ग्यारह, बारह, तेरह, चौदह, पंद्रह/पन्द्रह, सोलह, "
            "सत्रह, अठारह, उन्नीस, बीस, तीस, चालीस, पचास, साठ, सत्तर, अस्सी, नब्बे",
        "ordinals": "पहला/प्रथम, दूसरा/द्वितीय, तीसरा/तृतीय, चौथा/चतुर्थ, पाँचवाँ/पांचवां/पंचम, छठा/षष्ठ, "
            "सातवाँ/सातवां/सप्तम, आठवाँ/आठवां/अष्टम, नौवाँ/नौवां/नवम, दसवाँ/दसवां/दशम, ग्यारहवाँ/ग्यारहवां, "
            "बारहवाँ/बारहवां, तेरहवाँ/तेरहवां, चौदहवाँ/चौदहवां, पंद्रहवाँ/पन्द्रहवाँ/पंद्रहवां, सोलहवाँ/सोलहवां, "
            "सत्रहवाँ/सत्रहवां, अठारहवाँ/अठारहवां, उन्नीसवाँ/उन्नीसवां, बीसवाँ/बीसवां, तीसवाँ/तीसवां, "
            "चालीसवाँ/चालीसवां, पचासवाँ/पचासवां, साठवाँ/साठवां, सत्तरवाँ/सत्तरवां, अस्सीवाँ/अस्सीवां, "
            "नब्बेवाँ/नब्बेवां",
    },
}
