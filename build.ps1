# Build Windows: tạo dist\ThueDienTu\ThueDienTu.exe rồi đóng gói Setup bằng Inno Setup
$ErrorActionPreference = "Stop"
pyinstaller --noconfirm --clean --windowed --name ThueDienTu --icon assets\app.ico `
  --add-data "web;web" --add-data "captcha_map.json;." --add-data "assets\app.ico;assets" `
  --collect-all ddddocr --collect-all onnxruntime --collect-all webview --collect-all playwright `
  --collect-submodules keyring --hidden-import keyring.backends.Windows `
  --hidden-import tai_hoa_don --hidden-import tai_to_khai --hidden-import bang_ke --hidden-import captcha --hidden-import hd_view --hidden-import pdf_goc --hidden-import nhap_pdf --hidden-import web_ncc --hidden-import ct_cong --hidden-import doc_pdf --hidden-import pdfplumber --collect-all pdfminer --collect-all pypdfium2 --collect-all pypdfium2_raw --hidden-import pypdf --hidden-import dieu_khien `
  server.py
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
& $iscc installer\setup.iss
