;;; ==========================================================================
;;; PanelSchematic.lsp  -  PANEL SCHEDULE TO AUTOCAD, step 2 of 2
;;; --------------------------------------------------------------------------
;;; Draws a schematic (single line) diagram of every panel in the CSV file
;;; written by the Revit tool PanelSchedule_Export_To_AutoCAD.py, using the
;;; breaker and title blocks that already exist in the current drawing.
;;;
;;;   APPLOAD  PanelSchematic.lsp, then:
;;;     PSCHEM    draw the schematics (pick the CSV, the panels, a point)
;;;     PSBLOCKS  list the blocks of this drawing with their attribute tags
;;;     PSCOLS    list the columns ({tokens}) and the panels of a CSV file
;;;     PSRESET   forget the block substitutions chosen at PSCHEM prompts
;;;
;;; Each panel is drawn like this:
;;;
;;;        |  FROM MDB-01            <- incomer + texts    *PS:INCOMER-TEXT*
;;;       [M] 100A                   <- main breaker       *PS:MAIN-RULES*
;;;        |  100A BUSBAR            <- busbar text        *PS:BUS-TEXT*
;;;   =====+==========================  busbar
;;;             |      |      |
;;;            [B]    [B]    [B]     <- one breaker per circuit
;;;             |      |      |         (block chosen by *PS:BREAKER-RULES*)
;;;   +--------+------+------+------+
;;;   | CKT No.|  1   |  2   |  3   |  <- table rows       *PS:TABLE-ROWS*
;;;   | ...    |      |      |      |
;;;   +--------+------+------+------+
;;;   DB-GF-01                       <- title and summary  *PS:TITLE-TEXT*
;;;   SCHEMATIC DIAGRAM                                    *PS:SUMMARY-TEXT*
;;;
;;; Blocks are inserted at their own size (*PS:BLOCK-SCALE*) and their
;;; attributes are filled from the CSV (*PS:...-ATTRIBUTES*). A breaker
;;; block should be drawn upright with its base point on the wire; the
;;; routine measures the block's lines, arcs and circles to join the wires
;;; to its top and bottom. Every other distance below is given for a breaker
;;; about 10 units tall and is scaled to your real blocks (*PS:SCALE*).
;;;
;;; A block named in the settings that is not in the drawing is asked for
;;; once (pick one of your blocks by name or number); the choice is
;;; remembered on this computer until PSRESET.
;;;
;;; TEMPLATES: text such as "{Rating (A)}A {Poles}P". Each {Column} is
;;; replaced by that CSV column's value (column names are not case
;;; sensitive). {A|B} uses column B when A is empty. A word whose columns
;;; are empty is dropped with the text stuck to it (write units right
;;; after the token, as in "{Rating (A)}A"), and a template whose columns
;;; are all empty gives no text at all. PSCOLS lists the columns of a CSV.
;;;
;;; Works in AutoCAD 2015+ (Windows and Mac) and AutoCAD LT 2024+: plain
;;; AutoLISP, no ActiveX. One UNDO removes everything a PSCHEM run drew.
;;; ==========================================================================


;;; ==========================================================================
;;; SETTINGS  -  edit these to match your blocks and drawing standard
;;; ==========================================================================

;; Breaker block for each circuit. Rules are tried from the top and the
;; first one that matches gives the block. Each rule is
;;     (TEMPLATE  PATTERN  BLOCK-NAME)
;; TEMPLATE is expanded for the circuit and tested against PATTERN, a
;; wildcard pattern (* ? # @ and "a,b" for either) - not case sensitive.
;; (nil nil "X") always matches. A circuit with a value in the CSV column
;; "Block" (Revit circuit parameter "Schematic Block") uses that block and
;; skips the rules. Block-name nil draws the wire without a breaker.
(setq *PS:BREAKER-RULES*
  '(;; ("{Load Name}" "*SOCKET*,*S/O*" "RCBO-1P")   ; example: by load name
    ;; ("{Kind}"      "SPARE"           "MCB-SPARE") ; example: spares
    ("{Poles}" "1"   "MCB-1P")
    ("{Poles}" "2"   "MCB-2P")
    ("{Poles}" "3,4" "MCB-3P")
    (nil       nil   "MCB-1P")))

;; Main breaker (incomer) block, tested against the panel's values.
;; Block-name nil draws the incomer without a main breaker.
(setq *PS:MAIN-RULES*
  '(("{Panel Phases}" "1,2" "MCB-2P")
    (nil              nil   "MCCB-4P")))

;; Optional block placed under each panel (frame / title box), e.g.
;; "DB-TITLE". Its top-left corner is placed under the summary texts.
(setq *PS:TITLE-BLOCK* nil)

;; Attribute values, (TAG . TEMPLATE). Tags a block does not have are
;; skipped, so one list can serve several blocks. Tags are not case
;; sensitive. Run PSBLOCKS to see the tags of your blocks.
(setq *PS:BREAKER-ATTRIBUTES*
  '(("CKT"         . "{Circuit Number}")
    ("CCT"         . "{Circuit Number}")
    ("CKT_NO"      . "{Circuit Number}")
    ("CKTNO"       . "{Circuit Number}")
    ("CIRCUIT"     . "{Circuit Number}")
    ("CIRCUIT_NO"  . "{Circuit Number}")
    ("WAY"         . "{Circuit Number}")
    ("RATING"      . "{Rating (A)}A")
    ("AMP"         . "{Rating (A)}A")
    ("AMPS"        . "{Rating (A)}A")
    ("TRIP"        . "{Rating (A)}A")
    ("CB_RATING"   . "{Rating (A)}A")
    ("MCB"         . "{Rating (A)}A")
    ("FRAME"       . "{Frame (A)}AF")
    ("POLE"        . "{Poles}P")
    ("POLES"       . "{Poles}P")
    ("PHASE"       . "{Phase}")
    ("PH"          . "{Phase}")
    ("CABLE"       . "{Wire Size}")
    ("CABLE_SIZE"  . "{Wire Size}")
    ("WIRE"        . "{Wire Size}")
    ("WIRE_SIZE"   . "{Wire Size}")
    ("LOAD"        . "{Apparent Load (kVA)}kVA")
    ("KVA"         . "{Apparent Load (kVA)}")
    ("KW"          . "{True Load (kW)}")
    ("DESC"        . "{Load Name}")
    ("DESCRIPTION" . "{Load Name}")
    ("LOAD_NAME"   . "{Load Name}")
    ("NAME"        . "{Load Name}")))

(setq *PS:MAIN-ATTRIBUTES*
  '(("RATING"      . "{Panel MCB Rating (A)|Panel Mains (A)}A")
    ("AMP"         . "{Panel MCB Rating (A)|Panel Mains (A)}A")
    ("AMPS"        . "{Panel MCB Rating (A)|Panel Mains (A)}A")
    ("TRIP"        . "{Panel MCB Rating (A)|Panel Mains (A)}A")
    ("POLE"        . "{Panel Phases}P")
    ("POLES"       . "{Panel Phases}P")
    ("CABLE"       . "{Feeder Wire Size}")
    ("FROM"        . "{Panel Supply From}")
    ("PANEL"       . "{Panel Name}")
    ("DB"          . "{Panel Name}")
    ("NAME"        . "{Panel Name}")))

(setq *PS:TITLE-ATTRIBUTES*
  '(("PANEL"       . "{Panel Name}")
    ("DB"          . "{Panel Name}")
    ("NAME"        . "{Panel Name}")
    ("TITLE"       . "{Panel Name} SCHEMATIC DIAGRAM")
    ("LOCATION"    . "{Panel Location}")
    ("FROM"        . "{Panel Supply From}")
    ("VOLTAGE"     . "{Panel Voltage}")
    ("MAINS"       . "{Panel Mains}")
    ("LOAD"        . "{Panel Total Connected Load}")
    ("DEMAND"      . "{Panel Total Demand Load}")))

;; Table under the breakers, one list per row:
;;     (LABEL  TEMPLATE  ROW-HEIGHT  TEXT-ROTATION)
;; Rotation 90 writes the text upwards (for long values).
(setq *PS:TABLE-ROWS*
  '(("CIRCUIT No."  "{Circuit Number}"         6.0   0)
    ("PHASE"        "{Phase}"                  6.0   0)
    ("BREAKER"      "{Rating (A)}A {Poles}P"  14.0  90)
    ("CABLE SIZE"   "{Wire Size}"             28.0  90)
    ("LOAD (kVA)"   "{Apparent Load (kVA)}"   10.0  90)
    ("DESCRIPTION"  "{Load Name}"             30.0  90)))

;; Texts next to the incomer (top to bottom), beside the main breaker
;; (only when its block has no attributes to show), above the busbar, and
;; under the table - for the last two: (TEMPLATE  SIZE) where SIZE
;; multiplies *PS:TEXT-HEIGHT*. Lines whose columns are all empty are left
;; out.
(setq *PS:INCOMER-TEXT*
  '("FROM {Panel Supply From}"
    "{Feeder Wire Size}"))
(setq *PS:MAIN-TEXT*    '("{Panel MCB Rating (A)|Panel Mains (A)}A"))
(setq *PS:BUS-TEXT*     "{Panel Mains (A)}A BUSBAR  {Panel Distribution System}")
(setq *PS:TITLE-TEXT*
  '(("{Panel Name}"                 2.0)
    ("SCHEMATIC DIAGRAM"            1.2)))
(setq *PS:SUMMARY-TEXT*
  '(("LOCATION : {Panel Location}"                                  1.0)
    ("SUPPLY : {Panel Voltage}, {Panel Phases} PHASE, {Panel Wires} WIRE" 1.0)
    ("TOTAL CONNECTED LOAD : {Panel Total Connected Load}"           1.0)
    ("TOTAL DEMAND LOAD : {Panel Total Demand Load}"                 1.0)))

;; Sizes, for a breaker block about 10 units tall (see *PS:SCALE*).
(setq *PS:SCALE*           nil)   ; nil = automatic from the breaker block;
                                  ; or a number to multiply the sizes below
(setq *PS:BLOCK-SCALE*     1.0)   ; insertion scale of all blocks
(setq *PS:BREAKER-ROTATION* 0)    ; degrees, if your blocks lie sideways
(setq *PS:MAIN-ROTATION*   0)
(setq *PS:TEXT-HEIGHT*     2.0)
(setq *PS:MIN-WIDTH-FACTOR* 0.5)  ; long texts are squeezed down to this
(setq *PS:CKT-SPACING*     12.0)  ; distance between circuits (minimum)
(setq *PS:LABEL-WIDTH*     30.0)  ; width of the table's label column
(setq *PS:INCOMER-LEN*     16.0)  ; top of incomer to main breaker
(setq *PS:MAIN-TO-BUS*      8.0)  ; main breaker to busbar
(setq *PS:BUS-DROP*         5.0)  ; busbar to top of each breaker
(setq *PS:TAIL*             6.0)  ; bottom of breakers to the table
(setq *PS:BUS-WIDTH*        0.8)  ; busbar polyline width
(setq *PS:PANEL-GAP*       40.0)  ; space between panels
(setq *PS:PANELS-PER-ROW*   3)    ; panels side by side before a new row

;; Spaces (empty slots): T = keep a column for them in the table (no
;; breaker is drawn), nil = leave them out.
(setq *PS:DRAW-SPACES*     nil)

;; CSV column that tells panels apart, and an optional text style
;; (nil = current style).
(setq *PS:PANEL-COLUMN*    "Panel Name")
(setq *PS:TEXT-STYLE*      nil)

;; Layers: (ROLE  NAME  COLOUR). Created when missing.
(setq *PS:LAYERS*
  '(("WIRE"   "E-SCHEM-WIRE"   7)
    ("BUS"    "E-SCHEM-BUS"    1)
    ("SYMBOL" "E-SCHEM-SYMBOL" 7)
    ("TEXT"   "E-SCHEM-TEXT"   2)
    ("TABLE"  "E-SCHEM-TABLE"  8)))

;;; ==========================================================================
;;; END OF SETTINGS
;;; ==========================================================================


(setq *ps:alias-env* "PanelSchematicBlockAliases")

;;; --------------------------------------------------------------------------
;;; Small helpers
;;; --------------------------------------------------------------------------
(defun ps:pt (x y) (list (float x) (float y) 0.0))

(defun ps:dtr (deg) (* pi (/ (float deg) 180.0)))

(defun ps:trim (s) (vl-string-trim " \t" s))

(defun ps:num (x) (if (numberp x) (float x) 0.0))

(defun ps:join (strings sep / out)
  (setq out "")
  (foreach s strings
    (setq out (if (= out "") s (strcat out sep s))))
  out)

(defun ps:split (s sep / out i)
  ;; split string S on the one-character string SEP
  (while (setq i (vl-string-search sep s))
    (setq out (cons (substr s 1 i) out)
          s   (substr s (+ i 2))))
  (reverse (cons s out)))

(defun ps:upcase-keys (alist)
  (mapcar '(lambda (pair) (cons (strcase (car pair)) (cdr pair))) alist))

(defun ps:note (msg)
  (setq *ps:notes* (cons msg *ps:notes*)))

(defun ps:remember (item lst)
  ;; LST with ITEM added at the end once
  (if (member item lst) lst (append lst (list item))))

;;; --------------------------------------------------------------------------
;;; CSV file
;;; --------------------------------------------------------------------------
(defun ps:strip-bom (s)
  (cond
    ((= s "") s)
    ((= (ascii s) 65279) (substr s 2))
    ((and (>= (strlen s) 3)
          (= (substr s 1 3) (strcat (chr 239) (chr 187) (chr 191))))
     (substr s 4))
    (t s)))

(defun ps:count-outside-quotes (line code / n quoted)
  (setq n 0)
  (foreach c (vl-string->list line)
    (cond ((= c 34) (setq quoted (not quoted)))
          ((and (= c code) (not quoted)) (setq n (1+ n)))))
  n)

(defun ps:detect-separator (header / best count)
  ;; comma, semicolon (Excel in some regions) or tab
  (setq best (list 0 44))
  (foreach code '(44 59 9)
    (setq count (ps:count-outside-quotes header code))
    (if (> count (car best)) (setq best (list count code))))
  (cadr best))

(defun ps:split-csv (line code / codes c field fields quoted)
  (setq codes (vl-string->list line))
  (while codes
    (setq c (car codes) codes (cdr codes))
    (cond
      (quoted
       (cond ((and (= c 34) codes (= (car codes) 34))
              (setq field (cons 34 field) codes (cdr codes)))
             ((= c 34) (setq quoted nil))
             (t (setq field (cons c field)))))
      ((= c 34) (setq quoted t))
      ((= c code)
       (setq fields (cons (ps:trim (vl-list->string (reverse field))) fields)
             field  nil))
      (t (setq field (cons c field)))))
  (reverse (cons (ps:trim (vl-list->string (reverse field))) fields)))

(defun ps:open-read (path / f)
  ;; UTF-8 when the AutoLISP engine supports it (AutoCAD 2021+, LISPSYS
  ;; 1 or 2), otherwise the system code page
  (setq f (vl-catch-all-apply 'open (list path "r" "utf8")))
  (if (or (null f) (vl-catch-all-error-p f))
    (setq f (open path "r")))
  f)

(defun ps:read-csv (path / f line header code rows i)
  ;; Sets *ps:columns* (("NAME" . index) ...) and *ps:header*, returns the
  ;; data rows as lists of strings, or nil.
  (setq *ps:columns* nil *ps:header* nil)
  (if (setq f (ps:open-read path))
    (progn
      (while (setq line (read-line f))
        (cond
          ((= (ps:trim line) "") nil)
          ((null header)
           (setq header (ps:strip-bom line)
                 code   (ps:detect-separator header)
                 *ps:header* (ps:split-csv header code)
                 i      0)
           (foreach name *ps:header*
             (if (not (assoc (strcase name) *ps:columns*))
               (setq *ps:columns* (cons (cons (strcase name) i) *ps:columns*)))
             (setq i (1+ i))))
          (t (setq rows (cons (ps:split-csv line code) rows)))))
      (close f)
      (reverse rows))))

(defun ps:val (row name / i v)
  ;; value of column NAME in ROW, "" when missing (no warning)
  (if (and (setq i (cdr (assoc (strcase name) *ps:columns*)))
           (setq v (nth i row)))
    v
    ""))

(defun ps:get (row name)
  ;; as ps:val, but notes columns that are not in the CSV file
  (if (not (assoc (strcase name) *ps:columns*))
    (setq *ps:missing-columns* (ps:remember name *ps:missing-columns*)))
  (ps:val row name))

(defun ps:token (row token / value)
  ;; "A|B|C" -> first non-empty of columns A, B, C
  (setq value "")
  (foreach name (ps:split token "|")
    (if (= value "") (setq value (ps:get row (ps:trim name)))))
  value)

(defun ps:template-words (template / words word depth)
  ;; split TEMPLATE on spaces that are not inside {...}
  (setq word nil depth 0)
  (foreach c (vl-string->list template)
    (cond ((= c 123) (setq depth (1+ depth) word (cons c word)))
          ((= c 125) (setq depth (max 0 (1- depth)) word (cons c word)))
          ((and (= c 32) (= depth 0))
           (setq words (cons (vl-list->string (reverse word)) words) word nil))
          (t (setq word (cons c word)))))
  (reverse (cons (vl-list->string (reverse word)) words)))

(defun ps:expand-word (word row / out i j value tokens filled)
  ;; (text tokens filled) for one word of a template
  (setq out "" tokens 0 filled 0)
  (while (and (setq i (vl-string-search "{" word))
              (setq j (vl-string-search "}" word i)))
    (setq value  (ps:token row (substr word (+ i 2) (- j i 1)))
          tokens (1+ tokens)
          out    (strcat out (substr word 1 i) value)
          word   (substr word (+ j 2)))
    (if (/= value "") (setq filled (1+ filled))))
  (list (strcat out word) tokens filled))

(defun ps:expand (template row / part kept tokens filled)
  ;; Replace every {Column} of TEMPLATE by the row's value. A word whose
  ;; columns are all empty is left out with the text stuck to it, so
  ;; "{Rating (A)}A {Poles}P" gives "1P", not "A 1P", when the rating is
  ;; empty; a template whose columns are all empty gives "".
  (setq tokens 0 filled 0)
  (foreach word (ps:template-words (if template template ""))
    (setq part   (ps:expand-word word row)
          tokens (+ tokens (cadr part))
          filled (+ filled (caddr part)))
    (if (or (zerop (cadr part)) (> (caddr part) 0))
      (setq kept (cons (car part) kept))))
  (if (and (> tokens 0) (= filled 0))
    ""
    (ps:trim (ps:join-keep-empty (reverse kept) " "))))

(defun ps:join-keep-empty (strings sep / out first)
  ;; join that keeps empty strings (so double spaces survive)
  (setq out "" first t)
  (foreach s strings
    (setq out (if first s (strcat out sep s)) first nil))
  out)

(defun ps:group-panels (rows / names name group groups)
  ;; ((panel-name row row ...) ...) in the order panels first appear
  (foreach row rows
    (setq name (ps:val row *PS:PANEL-COLUMN*))
    (if (not (member name names)) (setq names (cons name names))))
  (foreach name (reverse names)
    (setq group (vl-remove-if-not
                  '(lambda (row) (= (ps:val row *PS:PANEL-COLUMN*) name))
                  rows))
    (setq groups (cons (cons name (ps:sort-rows group)) groups)))
  (reverse groups))

(defun ps:sort-rows (rows / keys i)
  ;; by the "Seq" column when the file has one (file order breaks ties)
  (if (assoc "SEQ" *ps:columns*)
    (progn
      (setq i 0)
      (setq keys (mapcar '(lambda (row)
                            (setq i (1+ i))
                            (+ (* 100000.0 (atoi (ps:val row "Seq"))) i))
                         rows))
      (mapcar '(lambda (index) (nth index rows)) (vl-sort-i keys '<)))
    rows))

(defun ps:drawn-rows (rows)
  (if *PS:DRAW-SPACES*
    rows
    (vl-remove-if '(lambda (row) (= (strcase (ps:val row "Kind")) "SPACE"))
                  rows)))

;;; --------------------------------------------------------------------------
;;; Blocks: lookup, substitutes, size
;;; --------------------------------------------------------------------------
(defun ps:user-blocks (/ entry name names)
  ;; names of the drawing's own blocks (no layouts, anonymous or xrefs)
  (setq entry (tblnext "BLOCK" t))
  (while entry
    (setq name (cdr (assoc 2 entry)))
    (if (and (/= (substr name 1 1) "*")
             (zerop (logand 20 (cdr (assoc 70 entry)))))   ; xref, xref-dependent
      (setq names (cons name names)))
    (setq entry (tblnext "BLOCK")))
  (vl-sort names '<))

(defun ps:load-aliases (/ text pair)
  (setq *ps:aliases* nil)
  (setq text (vl-catch-all-apply 'getenv (list *ps:alias-env*)))
  (if (and text (not (vl-catch-all-error-p text)) (/= text ""))
    (foreach item (ps:split text "|")
      (setq pair (ps:split item "="))
      (if (and (= (length pair) 2) (/= (car pair) ""))
        (setq *ps:aliases*
               (cons (cons (strcase (car pair)) (cadr pair)) *ps:aliases*))))))

(defun ps:save-aliases ()
  (vl-catch-all-apply
    'setenv
    (list *ps:alias-env*
          (ps:join (mapcar '(lambda (pair) (strcat (car pair) "=" (cdr pair)))
                           (vl-remove-if '(lambda (pair) (= (cdr pair) ""))
                                         *ps:aliases*))
                   "|"))))

(defun ps:ask-substitute (name / blocks i answer choice)
  ;; NAME is not in the drawing: ask once for a block to use instead
  (setq blocks (ps:user-blocks))
  (princ (strcat "\n\nBlock \"" name "\" (from the settings) is not in this drawing."))
  (if blocks
    (progn
      (princ "\n  Blocks in this drawing:")
      (setq i 0)
      (foreach b blocks
        (setq i (1+ i))
        (princ (strcat (if (= 1 (rem i 4)) "\n    " "   ")
                       (itoa i) "=" b)))))
  (while (null choice)
    (setq answer (ps:trim (getstring t (strcat "\nBlock to use for \"" name
                     "\" (name or number, Enter = draw a box instead): "))))
    (cond
      ((= answer "") (setq choice ""))
      ((and (> (atoi answer) 0) (<= (atoi answer) (length blocks))
            (= answer (itoa (atoi answer))))
       (setq choice (nth (1- (atoi answer)) blocks)))
      ((tblsearch "BLOCK" answer) (setq choice answer))
      (t (princ (strcat "\n  \"" answer "\" is not a block of this drawing.")))))
  (setq *ps:aliases* (cons (cons (strcase name) choice) *ps:aliases*))
  (if (/= choice "") (ps:save-aliases))
  choice)

(defun ps:resolve-block (name / alias)
  ;; block actually used for NAME: itself, a substitute, or "" (box)
  (cond
    ((or (null name) (= name "")) nil)
    ((tblsearch "BLOCK" name) name)
    ((and (setq alias (assoc (strcase name) *ps:aliases*))
          (or (= (cdr alias) "") (tblsearch "BLOCK" (cdr alias))))
     (cdr alias))
    (t (ps:ask-substitute name))))

(defun ps:rule-block (rules row / found)
  (foreach rule rules
    (if (and (null found)
             (or (null (car rule))
                 (wcmatch (strcase (ps:expand (car rule) row))
                          (strcase (cadr rule)))))
      (setq found (list (caddr rule)))))
  (car found))

(defun ps:breaker-name (row / forced)
  (setq forced (ps:val row "Block"))
  (if (/= forced "") forced (ps:rule-block *PS:BREAKER-RULES* row)))

(defun ps:box-add (box p)
  (if box
    (list (min (car box) (car p)) (min (cadr box) (cadr p))
          (max (caddr box) (car p)) (max (cadddr box) (cadr p)))
    (list (car p) (cadr p) (car p) (cadr p))))

(defun ps:box-corners (box)
  (list (list (car box) (cadr box)) (list (caddr box) (cadr box))
        (list (caddr box) (cadddr box)) (list (car box) (cadddr box))))

(defun ps:transform-box (box sx sy ang dx dy / out x y)
  ;; scale, rotate (radians) and move a box; returns the new bounding box
  (foreach p (ps:box-corners box)
    (setq x (* sx (car p)) y (* sy (cadr p)))
    (setq out (ps:box-add out
                (list (+ dx (- (* x (cos ang)) (* y (sin ang))))
                      (+ dy (+ (* x (sin ang)) (* y (cos ang))))))))
  out)

(defun ps:definition-box (name depth / head base e d kind box r c sub)
  ;; extents of a block's geometry relative to its base point (texts and
  ;; attributes are ignored, so they do not move the wire connections)
  (if (setq head (tblobjname "BLOCK" name))
    (progn
      (setq base (cdr (assoc 10 (entget head)))
            e    (entnext head))
      (while (and e (/= "ENDBLK" (setq kind (cdr (assoc 0 (setq d (entget e)))))))
        (cond
          ((= kind "LINE")
           (setq box (ps:box-add (ps:box-add box (cdr (assoc 10 d)))
                                 (cdr (assoc 11 d)))))
          ((member kind '("LWPOLYLINE" "SOLID" "TRACE" "3DFACE"))
           (foreach item d
             (if (member (car item) '(10 11 12 13))
               (setq box (ps:box-add box (cdr item))))))
          ((member kind '("VERTEX" "POINT"))
           (setq box (ps:box-add box (cdr (assoc 10 d)))))
          ((member kind '("CIRCLE" "ARC"))
           (setq c (cdr (assoc 10 d)) r (cdr (assoc 40 d)))
           (setq box (ps:box-add (ps:box-add box (list (- (car c) r) (- (cadr c) r)))
                                 (list (+ (car c) r) (+ (cadr c) r)))))
          ((= kind "ELLIPSE")
           (setq c (cdr (assoc 10 d))
                 r (distance '(0.0 0.0) (cdr (assoc 11 d))))
           (setq box (ps:box-add (ps:box-add box (list (- (car c) r) (- (cadr c) r)))
                                 (list (+ (car c) r) (+ (cadr c) r)))))
          ((and (= kind "INSERT") (< depth 4)
                (setq sub (ps:definition-box (cdr (assoc 2 d)) (1+ depth))))
           (setq sub (ps:transform-box sub
                       (ps:num (cond ((cdr (assoc 41 d))) (1.0)))
                       (ps:num (cond ((cdr (assoc 42 d))) (1.0)))
                       (ps:num (cdr (assoc 50 d)))
                       (car (cdr (assoc 10 d))) (cadr (cdr (assoc 10 d)))))
           (setq box (ps:box-add (ps:box-add box (list (car sub) (cadr sub)))
                                 (list (caddr sub) (cadddr sub))))))
        (setq e (entnext e)))
      (if box
        (list (- (car box) (car base)) (- (cadr box) (cadr base))
              (- (caddr box) (car base)) (- (cadddr box) (cadr base)))))))

(defun ps:placed-box (name rotation / hit box)
  ;; extents of NAME as inserted (scale, rotation), cached
  (if (setq hit (assoc (list name rotation) *ps:box-cache*))
    (cdr hit)
    (progn
      (if (setq box (ps:definition-box name 0))
        (setq box (ps:transform-box box *PS:BLOCK-SCALE* *PS:BLOCK-SCALE*
                                    (ps:dtr rotation) 0.0 0.0)))
      (setq *ps:box-cache* (cons (cons (list name rotation) box) *ps:box-cache*))
      box)))

(defun ps:block-tags (name / e d tags)
  (if (setq e (tblobjname "BLOCK" name))
    (while (and (setq e (entnext e))
                (/= "ENDBLK" (cdr (assoc 0 (setq d (entget e))))))
      (if (= "ATTDEF" (cdr (assoc 0 d)))
        (setq tags (cons (cdr (assoc 2 d)) tags)))))
  (reverse tags))

;;; --------------------------------------------------------------------------
;;; Drawing
;;; --------------------------------------------------------------------------
(defun ps:layer (role)
  (cond ((cadr (assoc role *PS:LAYERS*))) ("0")))

(defun ps:make-layers ()
  (foreach item *PS:LAYERS*
    (if (not (tblsearch "LAYER" (cadr item)))
      (entmake (list '(0 . "LAYER")
                     '(100 . "AcDbSymbolTableRecord")
                     '(100 . "AcDbLayerTableRecord")
                     (cons 2 (cadr item))
                     '(70 . 0)
                     (cons 62 (caddr item))
                     '(6 . "Continuous"))))))

(defun ps:line (p1 p2 role)
  (entmake (list '(0 . "LINE") (cons 8 (ps:layer role)) (cons 10 p1) (cons 11 p2))))

(defun ps:pline (points width closed role)
  (entmake
    (append
      (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") (cons 8 (ps:layer role))
            '(100 . "AcDbPolyline") (cons 90 (length points))
            (cons 70 (if closed 1 0)) (cons 43 width))
      (mapcar '(lambda (p) (list 10 (car p) (cadr p))) points))))

(defun ps:text (p str height rotation just room / style width-factor data box w)
  ;; JUST: "BL" "ML" "MC" "MR"; ROOM: longest allowed length or nil.
  ;; Texts that are too long are squeezed (width factor), not cut.
  (if (and str (/= str ""))
    (progn
      (setq style (if (and *PS:TEXT-STYLE* (tblsearch "STYLE" *PS:TEXT-STYLE*))
                    *PS:TEXT-STYLE*
                    (getvar "TEXTSTYLE"))
            width-factor (cond ((cdr (assoc 41 (tblsearch "STYLE" style))))
                               (1.0)))
      (setq data
        (list '(0 . "TEXT") (cons 8 (ps:layer "TEXT")) (cons 7 style)
              (cons 10 p) (cons 11 p) (cons 40 height) (cons 1 str)
              (cons 50 (ps:dtr rotation)) (cons 41 width-factor)
              (cons 72 (cdr (assoc just '(("BL" . 0) ("ML" . 0) ("MC" . 1) ("MR" . 2)))))
              (cons 73 (if (= just "BL") 0 2))))
      (if (and room (> room 0.0)
               (setq box (textbox data))
               (> (setq w (- (car (cadr box)) (car (car box)))) room))
        (setq data (subst (cons 41 (max *PS:MIN-WIDTH-FACTOR*
                                        (* width-factor (/ room w))))
                          (assoc 41 data) data)))
      (entmake data))))

(defun ps:text-lines (templates row x y height spacing / str)
  ;; left-aligned lines going down from Y; returns the y below the last
  (foreach template templates
    (setq str (ps:expand template row))
    (if (/= str "")
      (progn
        (ps:text (ps:pt x (- y height)) str height 0 "BL" nil)
        (setq y (- y (* height spacing))))))
  y)

(defun ps:fill-attributes (insert attributes row / e d tpl filled)
  ;; returns the number of attributes filled
  (setq e (entnext insert) filled 0)
  (while (and e (setq d (entget e)) (= "ATTRIB" (cdr (assoc 0 d))))
    (if (setq tpl (cdr (assoc (strcase (cdr (assoc 2 d))) attributes)))
      (progn
        (entmod (subst (cons 1 (ps:expand tpl row)) (assoc 1 d) d))
        (setq filled (1+ filled))))
    (setq e (entnext e)))
  (entupd insert)
  filled)

(defun ps:insert (name p rotation attributes row / before after)
  ;; plain -INSERT so dynamic, annotative and multi-line attribute blocks
  ;; behave exactly as when inserted by hand (ATTREQ is 0 during PSCHEM)
  (setq before (entlast))
  (vl-catch-all-apply 'setvar (list "CLAYER" (ps:layer "SYMBOL")))
  (command "_.-INSERT" name "_S" *PS:BLOCK-SCALE* "_R" rotation
           "_non" (trans p 0 1))
  (while (> (getvar "CMDACTIVE") 0) (command ""))
  (setq after (entlast))
  (if (and after (not (equal after before))
           (= "INSERT" (cdr (assoc 0 (entget after)))))
    (progn
      (setq *ps:filled* (ps:fill-attributes after attributes row))
      after)
    (progn (ps:note (strcat "Could not insert block " name ".")) nil)))

(defun ps:place-block (name x top rotation attributes row / box dx p)
  ;; Insert NAME with its geometry's top at TOP and its wire on X.
  ;; Returns (bottom-y right-x). NAME "" draws a box (block not found).
  (setq box (if (/= name "") (ps:placed-box name rotation)))
  (cond
    ((and (/= name "") box)
     ;; wire on the base point when the base point lies inside the block,
     ;; otherwise on the middle of the block
     (setq dx (if (and (<= (car box) 1e-6) (>= (caddr box) -1e-6))
                0.0
                (/ (+ (car box) (caddr box)) 2.0)))
     (ps:insert name (ps:pt (- x dx) (- top (cadddr box))) rotation attributes row)
     (list (- top (- (cadddr box) (cadr box))) (+ x (- (caddr box) dx))))
    ((/= name "")
     ;; block with no measurable geometry: insert on the wire as it is
     (ps:insert name (ps:pt x top) rotation attributes row)
     (list (- top (* 8.0 *ps:s*)) (+ x (* 2.5 *ps:s*))))
    (t
     (ps:pline (list (ps:pt (- x (* 2.5 *ps:s*)) top)
                     (ps:pt (+ x (* 2.5 *ps:s*)) top)
                     (ps:pt (+ x (* 2.5 *ps:s*)) (- top (* 8.0 *ps:s*)))
                     (ps:pt (- x (* 2.5 *ps:s*)) (- top (* 8.0 *ps:s*))))
               0.0 t "SYMBOL")
     (ps:line (ps:pt (- x (* 2.5 *ps:s*)) top)
              (ps:pt (+ x (* 2.5 *ps:s*)) (- top (* 8.0 *ps:s*))) "SYMBOL")
     (list (- top (* 8.0 *ps:s*)) (+ x (* 2.5 *ps:s*))))))

(defun ps:block-height (name rotation / box)
  (cond
    ((null name) 0.0)
    ((and (/= name "") (setq box (ps:placed-box name rotation)))
     (- (cadddr box) (cadr box)))
    (t (* 8.0 *ps:s*))))

(defun ps:block-width (name rotation / box)
  (cond
    ((null name) 0.0)
    ((and (/= name "") (setq box (ps:placed-box name rotation)))
     (- (caddr box) (car box)))
    (t (* 5.0 *ps:s*))))

(defun ps:draw-panel (rows org / s th sp lw n x0 y0 xin xr y ymain main
                                 result ybot ybus ytop ytab x i prow kind
                                 name h str width)
  ;; one panel; returns (width height)
  (setq s   *ps:s*
        th  (* *PS:TEXT-HEIGHT* s)
        sp  *ps:spacing*
        lw  (* *PS:LABEL-WIDTH* s)
        n   (max 1 (length rows))
        x0  (car org)
        y0  (cadr org)
        xin (+ x0 (* 0.5 lw))
        xr  (+ x0 lw (* n sp))
        prow (car rows))       ; panel values are on every row

  ;; incomer, its texts and the main breaker
  (setq y (ps:text-lines *PS:INCOMER-TEXT* prow (+ xin th) y0 th 1.6))
  (setq ymain (min (- y0 (* *PS:INCOMER-LEN* s)) (- y th)))
  (ps:line (ps:pt xin y0) (ps:pt xin ymain) "WIRE")
  (setq main (ps:resolve-block (ps:rule-block *PS:MAIN-RULES* prow)))
  (if main
    (progn
      (setq *ps:filled* 0
            result (ps:place-block main xin ymain *PS:MAIN-ROTATION*
                                   *ps:main-attributes* prow)
            ybot   (car result))
      ;; label beside the main breaker, unless its attributes show it
      (if (zerop *ps:filled*)
        (ps:text-lines *PS:MAIN-TEXT* prow (+ (cadr result) th)
                       (+ (/ (+ ymain ybot) 2.0) (* 0.5 th)) th 1.6)))
    (setq ybot ymain))
  (setq ybus (- ybot (* *PS:MAIN-TO-BUS* s)))
  (ps:line (ps:pt xin ybot) (ps:pt xin ybus) "WIRE")

  ;; busbar
  (ps:pline (list (ps:pt (- xin (* 2.0 s)) ybus)
                  (ps:pt (- xr (* 0.25 sp)) ybus))
            (* *PS:BUS-WIDTH* s) nil "BUS")
  (ps:text (ps:pt (+ xin th) (+ ybus th)) (ps:expand *PS:BUS-TEXT* prow)
           th 0 "BL" nil)

  ;; one breaker per circuit
  (setq ytop (- ybus (* *PS:BUS-DROP* s))
        ytab (- ytop *ps:max-height* (* *PS:TAIL* s))
        i    0)
  (foreach row rows
    (setq x    (+ x0 lw (* (+ i 0.5) sp))
          kind (strcase (ps:val row "Kind"))
          i    (1+ i))
    (if (/= kind "SPACE")
      (progn
        (setq name (ps:resolve-block (ps:breaker-name row)))
        (ps:line (ps:pt x ybus) (ps:pt x ytop) "WIRE")
        (setq ybot (if name
                     (car (ps:place-block name x ytop *PS:BREAKER-ROTATION*
                                          *ps:breaker-attributes* row))
                     ytop))
        (ps:line (ps:pt x ybot) (ps:pt x ytab) "WIRE"))))

  ;; table
  (setq y ytab)
  (ps:line (ps:pt x0 y) (ps:pt xr y) "TABLE")
  (foreach table-row *PS:TABLE-ROWS*
    (setq h (* (ps:num (caddr table-row)) s))
    (ps:text (ps:pt (+ x0 (* 0.5 th)) (- y (* 0.5 h))) (car table-row)
             th 0 "ML" (- lw th))
    (setq i 0)
    (foreach row rows
      (setq x   (+ x0 lw (* (+ i 0.5) sp))
            str (ps:expand (cadr table-row) row)
            i   (1+ i))
      (ps:text (ps:pt x (- y (* 0.5 h))) str th (cadddr table-row) "MC"
               (- (if (= 0 (cadddr table-row)) sp h) (* 0.6 th))))
    (setq y (- y h))
    (ps:line (ps:pt x0 y) (ps:pt xr y) "TABLE"))
  (ps:line (ps:pt x0 ytab) (ps:pt x0 y) "TABLE")
  (setq i 0)
  (repeat (1+ n)
    (ps:line (ps:pt (+ x0 lw (* i sp)) ytab) (ps:pt (+ x0 lw (* i sp)) y) "TABLE")
    (setq i (1+ i)))

  ;; title, summary and optional title block
  (setq y (- y th))
  (foreach line *PS:TITLE-TEXT*
    (setq y (ps:text-lines (list (car line)) prow x0 y
                           (* th (ps:num (cadr line))) 1.5)))
  (setq y (- y (* 0.5 th)))
  (foreach line *PS:SUMMARY-TEXT*
    (setq y (ps:text-lines (list (car line)) prow x0 y
                           (* th (ps:num (cadr line))) 1.6)))
  (setq width (- xr x0))
  (if (setq name (ps:resolve-block *PS:TITLE-BLOCK*))
    (progn
      (setq y (- y th))
      (cond
        ((= name "")
         (setq y (car (ps:place-block "" (+ x0 (* 2.5 s)) y 0 nil prow))))
        ((setq result (ps:placed-box name 0))
         ;; top-left corner of the block's geometry under the texts
         (ps:insert name (ps:pt (- x0 (car result)) (- y (cadddr result))) 0
                    *ps:title-attributes* prow)
         (setq width (max width (- (caddr result) (car result)))
               y     (- y (- (cadddr result) (cadr result)))))
        (t (ps:insert name (ps:pt x0 y) 0 *ps:title-attributes* prow)))))
  (list width (- y0 y)))

;;; --------------------------------------------------------------------------
;;; Choosing panels
;;; --------------------------------------------------------------------------
(defun ps:index-string (count / i out)
  (setq i 0 out "")
  (repeat count
    (setq out (if (= out "") (itoa i) (strcat out " " (itoa i))) i (1+ i)))
  out)

(defun ps:parse-list-value (value / out)
  ;; "0 2 5" (list_box value) -> (0 2 5)
  (foreach item (ps:split (ps:trim value) " ")
    (if (/= item "") (setq out (cons (atoi item) out))))
  (reverse out))

(defun ps:parse-numbers (text count / out range a b)
  ;; "1,3,5-7" -> zero-based indexes (0 2 4 5 6)
  (foreach item (ps:split text ",")
    (setq range (ps:split (ps:trim item) "-")
          a     (atoi (car range))
          b     (if (cadr range) (atoi (cadr range)) a))
    (while (<= a b)
      (if (and (> a 0) (<= a count)) (setq out (ps:remember (1- a) out)))
      (setq a (1+ a))))
  out)

(defun ps:choose-panels-dialog (labels / path f id all sel result)
  ;; multi-select list; returns indexes, "CANCEL", or nil if no dialog
  (setq path (vl-filename-mktemp "pschem" nil ".dcl"))
  (if (setq f (open path "w"))
    (progn
      (foreach line
        (list "pschem : dialog { label = \"Panel schematics - panels to draw\";"
              "  : list_box { key = \"panels\"; multiple_select = true;"
              "               width = 60; height = 20; }"
              "  : row { : button { key = \"all\";  label = \"Select all\"; }"
              "          : button { key = \"none\"; label = \"Clear\"; } }"
              "  ok_cancel; }")
        (write-line line f))
      (close f)
      (setq id (load_dialog path))
      (if (and (>= id 0) (not (new_dialog "pschem" id)))
        (progn (unload_dialog id) (setq id -1)))
      (if (>= id 0)
        (progn
          (start_list "panels")
          (foreach label labels (add_list label))
          (end_list)
          (setq all (ps:index-string (length labels)) sel all)
          (set_tile "panels" all)
          (action_tile "panels" "(setq sel $value)")
          (action_tile "all" "(set_tile \"panels\" all) (setq sel all)")
          (action_tile "none" "(set_tile \"panels\" \"\") (setq sel \"\")")
          (action_tile "accept" "(setq sel (get_tile \"panels\")) (done_dialog 1)")
          (action_tile "cancel" "(done_dialog 0)")
          (setq result (if (= (start_dialog) 1) (ps:parse-list-value sel) "CANCEL"))
          (unload_dialog id)))
      (vl-file-delete path)))
  result)

(defun ps:choose-panels-command (labels / i answer)
  (setq i 0)
  (foreach label labels
    (setq i (1+ i))
    (princ (strcat "\n  " (itoa i) ". " label)))
  (initget "All Select")
  (if (= (getkword (strcat "\nDraw [All/Select] <All>: ")) "Select")
    (progn
      (setq answer (getstring t "\nPanel numbers (e.g. 1,3,5-8): "))
      (ps:parse-numbers answer (length labels)))
    (ps:index-string-list (length labels))))

(defun ps:index-string-list (count / i out)
  (setq i count)
  (while (> i 0) (setq i (1- i) out (cons i out)))
  out)

(defun ps:choose-panels (panels / labels result)
  (setq labels (mapcar '(lambda (p)
                          (strcat (if (= (car p) "") "(no panel name)" (car p))
                                  "   (" (itoa (length (cdr p))) " rows)"))
                       panels))
  (if (= (length panels) 1)
    (list 0)
    (progn
      (setq result (vl-catch-all-apply 'ps:choose-panels-dialog (list labels)))
      (cond
        ((vl-catch-all-error-p result) (ps:choose-panels-command labels))
        ((= result "CANCEL") nil)
        ((null result) (ps:choose-panels-command labels))
        (t result)))))

;;; --------------------------------------------------------------------------
;;; Commands
;;; --------------------------------------------------------------------------
(defun ps:pick-csv (/ path)
  (setq path (getfiled "Panel schedule CSV (from Revit)"
                       (cond (*ps:last-csv*) ("")) "csv" 0))
  (if path (setq *ps:last-csv* path))
  path)

(defun ps:save-vars (names)
  (setq *ps:saved-vars* (mapcar '(lambda (n) (cons n (getvar n))) names)))

(defun ps:restore-vars ()
  (foreach pair *ps:saved-vars*
    (vl-catch-all-apply 'setvar (list (car pair) (cdr pair))))
  (setq *ps:saved-vars* nil))

(defun ps:undo-end ()
  (if *ps:undo-open*
    (progn
      (setq *ps:undo-open* nil)
      (vl-catch-all-apply
        (if command-s 'command-s 'command) (list "_.UNDO" "_End")))))

(defun ps:prepare (panels / names name box height width first)
  ;; resolve every block before drawing (prompts happen here), size the
  ;; drawing to the blocks and set the per-run globals
  (setq *ps:box-cache* nil)
  (foreach panel panels
    (ps:resolve-block (ps:rule-block *PS:MAIN-RULES* (cadr panel)))
    (foreach row (ps:drawn-rows (cdr panel))
      (if (/= (strcase (ps:val row "Kind")) "SPACE")
        (setq names (ps:remember (ps:resolve-block (ps:breaker-name row)) names)))))
  (ps:resolve-block *PS:TITLE-BLOCK*)
  ;; scale: from the first real breaker block
  (foreach name names
    (if (and (null first) name (/= name "")
             (setq box (ps:placed-box name *PS:BREAKER-ROTATION*))
             (> (- (cadddr box) (cadr box)) 1e-9))
      (setq first (- (cadddr box) (cadr box)))))
  (setq *ps:s* (cond ((numberp *PS:SCALE*) (float *PS:SCALE*))
                     (first (/ first 10.0))
                     (1.0)))
  (setq height 0.0 width 0.0)
  (foreach name names
    (setq height (max height (ps:block-height name *PS:BREAKER-ROTATION*))
          width  (max width (ps:block-width name *PS:BREAKER-ROTATION*))))
  (setq *ps:max-height* height
        *ps:spacing* (max (* *PS:CKT-SPACING* *ps:s*)
                          (+ width (* 2.0 *PS:TEXT-HEIGHT* *ps:s*)))
        *ps:breaker-attributes* (ps:upcase-keys *PS:BREAKER-ATTRIBUTES*)
        *ps:main-attributes* (ps:upcase-keys *PS:MAIN-ATTRIBUTES*)
        *ps:title-attributes* (ps:upcase-keys *PS:TITLE-ATTRIBUTES*)))

(defun c:PSCHEM (/ *error* path rows panels chosen base x y row-height column
                   size count report)
  (defun *error* (msg)
    (ps:undo-end)
    (ps:restore-vars)
    (if (not (wcmatch (strcase msg) "*CANCEL*,*QUIT*,*EXIT*,*BREAK*"))
      (princ (strcat "\nPanel schematic error: " msg)))
    (princ))

  (setq *ps:missing-columns* nil *ps:notes* nil)
  (ps:load-aliases)
  (cond
    ((null (setq path (ps:pick-csv))) nil)
    ((null (setq rows (ps:read-csv path)))
     (alert (strcat "No data rows were found in\n" path)))
    ((not (assoc (strcase *PS:PANEL-COLUMN*) *ps:columns*))
     (alert (strcat "The file has no \"" *PS:PANEL-COLUMN* "\" column.\n\n"
                    "Export it with the Revit tool \"Panel Schedule to AutoCAD\""
                    " or set *PS:PANEL-COLUMN* in PanelSchematic.lsp.")))
    ((null (setq panels (ps:group-panels rows))) nil)
    ((null (setq chosen (ps:choose-panels panels)))
     (princ "\nNo panel chosen."))
    (t
     (setq panels (mapcar '(lambda (i) (nth i panels)) chosen))
     (ps:save-vars '("CMDECHO" "OSMODE" "ATTREQ" "ATTDIA" "CLAYER"))
     (setvar "CMDECHO" 0)
     (ps:prepare panels)
     (if (setq base (getpoint "\nTop-left corner of the first schematic: "))
       (progn
         (setvar "OSMODE" 0)
         (setvar "ATTREQ" 0)
         (setvar "ATTDIA" 0)
         (command "_.UNDO" "_Begin")
         (setq *ps:undo-open* t)
         (ps:make-layers)
         (setq base (trans base 1 0)
               x (car base) y (cadr base) row-height 0.0 column 0 count 0)
         (foreach panel panels
           (setq size (ps:draw-panel (ps:drawn-rows (cdr panel)) (ps:pt x y))
                 count (+ count (length (ps:drawn-rows (cdr panel))))
                 row-height (max row-height (cadr size))
                 column (1+ column))
           (if (>= column *PS:PANELS-PER-ROW*)
             (setq x (car base)
                   y (- y row-height (* *PS:PANEL-GAP* *ps:s*))
                   row-height 0.0
                   column 0)
             (setq x (+ x (car size) (* *PS:PANEL-GAP* *ps:s*)))))
         (ps:undo-end)
         (setq report (list (strcat (itoa (length panels)) " panel schematic(s), "
                                    (itoa count) " circuit(s) drawn.")))
         (if (vl-remove-if-not '(lambda (a) (= (cdr a) "")) *ps:aliases*)
           (setq report
             (append report
               (list ""
                     "Boxes were drawn for these blocks (not in the drawing):"
                     (strcat "  " (ps:join (mapcar 'car (vl-remove-if-not
                                    '(lambda (a) (= (cdr a) "")) *ps:aliases*))
                                  ", "))
                     "Set the block names in the SETTINGS of PanelSchematic.lsp."))))
         (if *ps:missing-columns*
           (setq report
             (append report
               (list ""
                     "Columns used in the settings but not in the CSV (left blank):"
                     (strcat "  " (ps:join *ps:missing-columns* ", "))))))
         (if *ps:notes*
           (setq report (append report (list "") (reverse *ps:notes*))))
         (foreach line report (princ (strcat "\n" line)))
         (if (> (length report) 1) (alert (ps:join report "\n")))))
     (ps:restore-vars)))
  (princ))

(defun c:PSBLOCKS (/ tags box)
  (princ "\nBlocks in this drawing (name  [attribute tags]  size W x H):")
  (foreach name (ps:user-blocks)
    (setq tags (ps:block-tags name)
          box  (ps:definition-box name 0))
    (princ (strcat "\n  " name
                   "  [" (if tags (ps:join tags ", ") "no attributes") "]"
                   (if box
                     (strcat "  " (rtos (- (caddr box) (car box)) 2 2)
                             " x " (rtos (- (cadddr box) (cadr box)) 2 2))
                     ""))))
  (princ "\nPress F2 for the full list.")
  (princ))

(defun c:PSCOLS (/ path rows panels i)
  (if (and (setq path (ps:pick-csv)) (setq rows (ps:read-csv path)))
    (progn
      (princ (strcat "\n" (itoa (length *ps:header*)) " columns - use them as {tokens}:"))
      (setq i 0)
      (foreach name *ps:header*
        (setq i (1+ i))
        (princ (strcat (if (= 1 (rem i 3)) "\n  " "   |   ") "{" name "}")))
      (setq panels (ps:group-panels rows))
      (princ (strcat "\n\n" (itoa (length panels)) " panel(s):"))
      (foreach p panels
        (princ (strcat "\n  " (car p) "  (" (itoa (length (cdr p))) " rows)")))
      (princ "\nPress F2 for the full list.")))
  (princ))

(defun c:PSRESET ()
  (setq *ps:aliases* nil)
  (vl-catch-all-apply 'setenv (list *ps:alias-env* ""))
  (princ "\nBlock substitutions cleared; PSCHEM will ask again for missing blocks.")
  (princ))

(princ "\nPanelSchematic loaded:  PSCHEM = draw schematics,  PSBLOCKS = list blocks,  PSCOLS = list CSV columns.")
(princ)
