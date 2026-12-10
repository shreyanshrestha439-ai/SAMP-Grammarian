import os
from flask import Flask, request, render_template, send_file
from werkzeug.utils import secure_filename
from docx import Document
from src import checker

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

UPLOAD_FOLDER = "test"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@app.route("/", methods=["GET"])
def home():
    return render_template("index.html")


@app.route("/text", methods=["POST"])
def check_text():
    text = request.form.get("textupload", "").strip()

    if not text:
        return render_template("index.html", message="Please enter some text.")

    try:
        corrected, errors = checker.modify(text)
        return render_template(
            "index.html",
            wrong=text,
            correct=corrected,
            errors=errors
        )
    except Exception as e:
        app.logger.exception("Grammar check failed")
        return render_template(
            "index.html",
            message="Grammar checking failed. Please try again later."
        ), 500


@app.route("/file", methods=["POST"])
def upload_file():
    file = request.files.get("file")

    if not file or not file.filename:
        return render_template("index.html", message="Please select a Word document.")

    if not file.filename.lower().endswith(".docx"):
        return render_template("index.html", message="Only .docx files are supported.")

    filename = secure_filename(file.filename)

    try:
        document = Document(file)
        original_paragraphs = [p.text for p in document.paragraphs]
        corrected_paragraphs = []
        all_errors = []

        for paragraph in original_paragraphs:
            corrected, errors = checker.modify(paragraph)
            corrected_paragraphs.append(corrected)
            all_errors.extend(errors)

        result = Document()

        for paragraph in corrected_paragraphs:
            result.add_paragraph(paragraph)

        result_path = os.path.join(UPLOAD_FOLDER, "RESULT.docx")
        result.save(result_path)

        return render_template(
            "index.html",
            wrong="\n".join(original_paragraphs),
            correct="\n".join(corrected_paragraphs),
            errors=all_errors,
            download=True
        )

    except Exception:
        app.logger.exception("Word document processing failed")
        return render_template(
            "index.html",
            message="Could not process this document. Please check that it is a valid .docx file."
        ), 400


@app.route("/download")
def download():
    result_path = os.path.join(UPLOAD_FOLDER, "RESULT.docx")

    if not os.path.exists(result_path):
        return "No corrected document is available.", 404

    return send_file(
        result_path,
        as_attachment=True,
        download_name="CorrectLy_Result.docx"
    )


if __name__ == "__main__":
    app.run(debug=True)
