Rebuilding the documents
  data      : python3 - <<'PY' ... (see build scripts) - rfc_data.json holds min/median/max per scenario taken from results/all_runs.csv
  figures   : python3 make_rfc_figures.py   (RFC figures) ; python3 ../code/make_plots.py then copy results/plots/*.png to figures/
  RFC       : NODE_PATH=$(npm root -g) node build_rfc.js     -> RJDAP_RFC_Final.docx  (convert: soffice --headless --convert-to pdf)
  report    : NODE_PATH=$(npm root -g) node build_report.js  -> RJDAP_Technical_Report.docx
Requires Node + the 'docx' package, and LibreOffice for the PDF export.
