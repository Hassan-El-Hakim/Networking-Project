Rebuilding the documents (from docs/)
  data      : python3 make_rfc_data.py          -> rfc_data.json (from ../results)
  figures   : python3 make_rfc_figures.py       (RFC figures) ; python3 ../code/make_plots.py then copy ../results/plots/*.png to figures/
  RFC       : NODE_PATH=$(npm root -g) node build_rfc.js     -> RJDAP_RFC_Final.docx  (convert: soffice --headless --convert-to pdf)
  report    : NODE_PATH=$(npm root -g) node build_report.js  -> RJDAP_Technical_Report.docx
Requires Node + the 'docx' package, and LibreOffice for the PDF export.
The trace excerpts and the Loss sweep / Results prose contain some numbers typed by hand: re-check them after a rerun.
