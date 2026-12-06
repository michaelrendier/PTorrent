// GENERATED from core/python/ptorrent_core/sanitizers.py by releases/web/tools/build_sanitizers_js.py: do not edit here.
const SANITIZERS = [
 {
  "id": "control",
  "name": "Clean characters",
  "kind": "remove",
  "description": "Removes control and invisible characters.",
  "regex": [
   "[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f\\u200b\\ufeff\\ufffd]"
  ],
  "names": [
   "Clean characters"
  ],
  "actions": [
   "remove"
  ],
  "explain": [
   "control codes, sparing tab, newline and return",
   "zero-width space \\u200b",
   "byte-order mark \\ufeff",
   "the 'unreadable' mark \\ufffd"
  ]
 },
 {
  "id": "hyphen",
  "name": "Rejoin hyphens",
  "kind": "remove",
  "description": "Mends words split across two lines.",
  "regex": [
   "(?<=[^\\W\\d_])-\\n[ \\t]*(?=[a-zα-ω])"
  ],
  "names": [
   "Rejoin hyphens"
  ],
  "actions": [
   "remove"
  ],
  "explain": [
   "a letter of any alphabet comes before",
   "hyphen, line break, any indent",
   "the next line starts lowercase, so Gaul-/Rome is left alone"
  ]
 },
 {
  "id": "space",
  "name": "Tidy space",
  "kind": "remove",
  "description": "Collapses extra spaces and blank lines.",
  "regex": [
   "[^\\S\\n]+",
   "\\n\\s*\\n\\s*(?=\\n)"
  ],
  "names": [
   "Tidy space 1",
   "Tidy space 2"
  ],
  "actions": [
   "space",
   "newline"
  ],
  "explain": [
   "first: a run of whitespace other than newlines becomes one space",
   "second: three or more line breaks leave one blank line"
  ]
 },
 {
  "id": "teiheader",
  "name": "XML apparatus",
  "kind": "remove",
  "description": "Drops TEI header, editors' notes and references.",
  "regex": [
   "(?s)<(teiHeader|note|bibl|ref)\\b[^>]*?(?:/>|>.*?</\\1>)"
  ],
  "names": [
   "XML apparatus"
  ],
  "actions": [
   "space"
  ],
  "explain": [
   "(?s): the dot also matches newlines",
   "one of teiHeader, note, bibl, ref",
   "its attributes",
   "self-closing, or everything to the matching close",
   "limit: a note nested inside a note breaks it"
  ]
 },
 {
  "id": "tags",
  "name": "Markup tags",
  "kind": "remove",
  "description": "Removes XML and HTML tags (then &amp; and the like are decoded).",
  "regex": [
   "(?s)<!--.*?-->|<\\?.*?\\?>|<![^>]*>|</?[A-Za-z][^<>]*>"
  ],
  "names": [
   "Markup tags"
  ],
  "actions": [
   "space"
  ],
  "explain": [
   "comments",
   "XML declarations",
   "DOCTYPE and the like",
   "opening or closing tags; a letter is required, so 2<3 survives"
  ]
 },
 {
  "id": "gutenberg",
  "name": "Gutenberg wrapper",
  "kind": "remove",
  "description": "Drops the licence text around a Project Gutenberg book.",
  "regex": [
   "(?s)\\A.*?\\*\\*\\* ?START OF TH(?:E|IS) PROJECT GUTENBERG.*?\\*\\*\\*|\\*\\*\\* ?END OF TH(?:E|IS) PROJECT GUTENBERG.*\\Z"
  ],
  "names": [
   "Gutenberg wrapper"
  ],
  "actions": [
   "remove"
  ],
  "explain": [
   "from the very beginning through the START banner",
   "or from the END banner to the end of the file"
  ]
 },
 {
  "id": "urls",
  "name": "Links and emails",
  "kind": "remove",
  "description": "Removes web and mail addresses.",
  "regex": [
   "\\b(?:https?://|www\\.)[^\\s<>\\\"']*[^\\s<>\\\"'.,;:!?)\\]]|\\b[\\w.+-]+@[\\w-]+(?:\\.[\\w-]+)+"
  ],
  "names": [
   "Links and emails"
  ],
  "actions": [
   "remove"
  ],
  "explain": [
   "http://, https:// or www.",
   "the body of the link",
   "it cannot end in punctuation, so the sentence's own comma stays",
   "or name, @, a domain with a dot"
  ]
 },
 {
  "id": "citations",
  "name": "Citation marks",
  "kind": "remove",
  "description": "Removes [1], [2, 3], [edit].",
  "regex": [
   "\\[(?:\\d{1,3}(?:\\s*[,–-]\\s*\\d{1,3})*|citation needed|edit)\\]"
  ],
  "names": [
   "Citation marks"
  ],
  "actions": [
   "remove"
  ],
  "explain": [
   "a number, list or range in brackets",
   "or the wiki marks 'citation needed' and 'edit'",
   "an editor's word such as [cum] is kept"
  ]
 },
 {
  "id": "menus",
  "name": "Menu lines",
  "kind": "remove",
  "description": "Drops short lines that do not end like a sentence.",
  "regex": [
   "(?m)^(?![^\\n]*[.!?;·:][\\\"'”’)\\]]*[ \\t]*$)[^\\n]{0,60}$\\n?"
  ],
  "names": [
   "Menu lines"
  ],
  "actions": [
   "remove"
  ],
  "explain": [
   "(?m): ^ and $ work per line",
   "skip lines ending in sentence punctuation, even before a closing quote",
   "remove any other line of 60 characters or fewer",
   "risk: also removes headings, poetry and list items"
  ]
 },
 {
  "id": "latin_abbr",
  "name": "Latin names",
  "kind": "protect",
  "description": "Hides the period in C., M. and the like so Usage does not split there.",
  "regex": [
   "\\b(C|Cn|L|M|M'|P|Q|T|Ti|Sex|A|D|Ser|Sp|App|Mam|N|K)\\.(?=\\s+[A-Z])"
  ],
  "names": [
   "Latin names"
  ],
  "actions": [
   "protect"
  ],
  "explain": [
   "the Roman first-name abbreviations",
   "only when a capital letter follows",
   "the period becomes U+2024 and is put back afterwards"
  ]
 },
 {
  "id": "usage",
  "name": "Usage (complete sentences)",
  "kind": "keep",
  "description": "Keeps complete sentences only.",
  "regex": [
   "(?:(?<=[.!?][\\s\\\"”’)])|\\A|(?<=\\n))\\s*([A-ZÀ-ÞΑ-Ω\\\"“‘(](?:[^.!?\\n]|(?<=\\b[A-Z])\\.|(?<=\\b(?:Mr|Dr|St|vs))\\.|(?<=\\d)\\.(?=\\d)){15,}?[.!?][\\\"”’)]?)(?=\\s|\\Z)"
  ],
  "names": [
   "Usage (complete sentences)"
  ],
  "actions": [
   "keep"
  ],
  "explain": [
   "starts after a sentence end, a new line or the start of the text",
   "opens with a capital or a quote",
   "periods are allowed inside initials, Mr/Dr/St/vs and decimals",
   "at least 15 characters, stopping at the first end",
   "ends in . ! or ?",
   "limit: does not check for a verb (that needs a tagger)"
  ]
 },
 {
  "id": "greek",
  "name": "Greek sentences",
  "kind": "keep",
  "description": "Keeps Greek sentences, which end in . or the question mark ;",
  "regex": [
   "[^.;·\\u037e\\u0387\\n][^.;\\u037e\\n]{14,}?[.;\\u037e]"
  ],
  "names": [
   "Greek sentences"
  ],
  "actions": [
   "keep"
  ],
  "explain": [
   "starts on a character that is not punctuation",
   "15 or more characters",
   "ends in . or ;"
  ]
 },
 {
  "id": "words4",
  "name": "Four-word minimum",
  "kind": "keep",
  "description": "Keeps pieces that open with at least four words.",
  "regex": [
   "^(?:\\W*\\b[^\\W\\d_][\\w’'-]*\\b){4,}"
  ],
  "names": [
   "Four-word minimum"
  ],
  "actions": [
   "keep"
  ],
  "explain": [
   "a word starting with a letter",
   "at least four in a row"
  ]
 },
 {
  "id": "numeric",
  "name": "Numeric",
  "kind": "keep",
  "description": "Keeps numbers with their units.",
  "regex": [
   "(?<![\\w.])[-+−]?(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?(?:(?:[eE]|\\s?×\\s?10\\^?)[-+−]?\\d+)?(?:\\s?(?:%|‰|°[CF]?|[numkMGT]?(?:m|g|s|Hz|eV|K|Pa|J|W|V|A|B)\\b(?:\\^-?\\d+|[²³⁻¹]+)?))?"
  ],
  "names": [
   "Numeric"
  ],
  "actions": [
   "keep"
  ],
  "explain": [
   "not inside a word, so v2 is skipped",
   "sign, digits with or without thousands commas",
   "decimals",
   "exponent: e5 or ×10^23",
   "unit: percent, degrees, or a prefix and a unit"
  ]
 },
 {
  "id": "maths",
  "name": "Maths",
  "kind": "keep",
  "description": "Keeps LaTeX and lines carrying maths symbols.",
  "regex": [
   "(?s)\\$\\$.+?\\$\\$|(?<![\\\\$])\\$(?!\\s)[^$\\n]+?(?<![\\s\\\\])\\$(?!\\d)|\\\\\\[.+?\\\\\\]|\\\\\\(.+?\\\\\\)|\\\\begin\\{(equation|align|gather|multline)(\\*?)\\}.+?\\\\end\\{\\1\\2\\}",
   "(?m)^[^\\n]*[=≤≥≈≠∑∏∫√∂∇±×÷∈∀∃→↦⊂∞][^\\n]*$"
  ],
  "names": [
   "Maths 1",
   "Maths 2"
  ],
  "actions": [
   "keep",
   "keep"
  ],
  "explain": [
   "$$..$$, $..$ (not prices), \\[..\\], \\(..\\)",
   "named environments with a matching \\end",
   "second: any line with a maths symbol"
  ]
 },
 {
  "id": "python",
  "name": "Code: Python",
  "kind": "keep",
  "description": "Keeps lines that look like Python.",
  "regex": [
   "(?m)^[ \\t]*(?:def|class|import|from|return|if|elif|else|for|while|try|except|with|@)\\b[^\\n]*$"
  ],
  "names": [
   "Code: Python"
  ],
  "actions": [
   "keep"
  ],
  "explain": [
   "lines starting with a Python keyword",
   "weak: an English line starting 'for' matches too"
  ]
 },
 {
  "id": "c",
  "name": "Code: C",
  "kind": "keep",
  "description": "Keeps lines that look like C.",
  "regex": [
   "(?m)^[ \\t]*(?:#\\s*(?:include|define|if|ifdef|ifndef|endif)\\b[^\\n]*|[^\\n]*[;{}][ \\t]*(?://[^\\n]*)?)$"
  ],
  "names": [
   "Code: C"
  ],
  "actions": [
   "keep"
  ],
  "explain": [
   "preprocessor lines",
   "or lines ending in ; { or }"
  ]
 }
];
