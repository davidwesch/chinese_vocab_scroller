import zstandard as zstd
from pathlib import Path
import shutil
import sqlite3
import zipfile

DATA_PATH = Path("etl/chinese/no7z/data/")
INPUT_PATH = DATA_PATH / "input/"
TRANSFORM_PATH = DATA_PATH / "transform/"
OUTPUT_PATH = DATA_PATH / "output/"
DB_TRANSFORM_PATH = TRANSFORM_PATH / "hsk.db"
JSONL_PATH = DATA_PATH / "input/data/train.jsonl"
HSK7_FOLDERS = [
    "0000-0999", 
    "1000-1999", 
    "2000-2999", 
    "3000-3999", 
    "4000-4999", 
    "5000-5999"
]

# Only tracks audio files.
# This is used so that the client know which mp3 is from which zip file.
file_dict = {}

def add_file_dict_entry(zip_file, file_path):
    str_zip_file = str(zip_file)
    str_file_path = str(file_path)
    if file_dict.get(str_zip_file) is None:
        file_dict[str_zip_file] = []
    file_dict[str_zip_file].append(str_file_path)

def rename_dict_file_to_hash(zip_file, hash_value: str):
    if file_dict.get(str(zip_file)) is None:
        print(f"No entry found for {zip_file} in file_dict. Skipping rename.")
        return
    str_zip_file = str(zip_file)
    file_dict[hash_value] = file_dict[str_zip_file]
    del file_dict[str_zip_file]
    


def convert_all():
    print("Starting HSK Transform process...")
    remove_old_files()
    transform_json_to_sqlite()
    transform_audio_to_zip()
    create_schema_json()
    create_manifest()
    copy_audio_files_to_output() # Copy output audio files after creating schema and manifest to not include them. Path to audio files is saved in sqlite db.
    print("HSK Transform process completed.")

def create_manifest():
    print("Creating manifest of output files...")
    manifest = []
    for file_path in OUTPUT_PATH.rglob("*"):
        if file_path.is_file():
            relative_path = file_path.relative_to(OUTPUT_PATH)
            manifest.append(str(relative_path))
    manifest.sort()
    manifest_path = OUTPUT_PATH / "files.txt"
    with open(manifest_path, "w") as f:
        for item in manifest:
            f.write(f"{item}\n")
    print(f"Manifest created at {manifest_path}")

def create_schema_json():
    import json
    print("Creating schema.json for output files...")
    schema_path = TRANSFORM_PATH / "schema.json"
    with open(schema_path, "w") as f:
        json.dump(file_dict, f, indent=4)
    print(f"schema.json created at {schema_path}")

    cctx = zstd.ZstdCompressor(level=3)
    schema_archive_path = OUTPUT_PATH / "schema.json.zst"

    with open(schema_path, "rb") as f_in, open(schema_archive_path, "wb") as f_out:
        cctx.copy_stream(f_in, f_out)

def copy_audio_files_to_output():
    print("Copying audio files to output directory...")
    for audio_files in INPUT_PATH.rglob("audio/**/*.mp3"):
        if  not audio_files.is_file():
            continue
        if "slow" in audio_files.name.lower():
            continue
        relative_path = audio_files.relative_to(INPUT_PATH)
        output_file_path = OUTPUT_PATH / relative_path
        output_file_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(audio_files, output_file_path)

def remove_old_files():
    print("Removing old files...")
    delete_folder_contents(TRANSFORM_PATH)
    delete_folder_contents(OUTPUT_PATH)

def delete_folder_contents(folder_path):
    folder = Path(folder_path)
    if folder.exists() and folder.is_dir():
        for item in folder.iterdir():
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                delete_folder_contents(item)
                item.rmdir()

def transform_json_to_sqlite():
    print("Starting transformation of JSONL to SQLite database...")
    Path(DB_TRANSFORM_PATH).unlink(missing_ok=True)  
    Path(DB_TRANSFORM_PATH).parent.mkdir(parents=True, exist_ok=True)
    print(f"Creating SQLite database at {DB_TRANSFORM_PATH}...")
    with sqlite3.connect(DB_TRANSFORM_PATH) as conn:
        print(f"Connected to SQLite database at {DB_TRANSFORM_PATH}")
        print("Creating HSK database...")
        create_hsk_db(conn)
        print("Inserting data into HSK database...")
        insert_into_hsk_db(conn)
        print("Committing changes...")
        conn.commit()
        print("Vacuuming database to optimize...")
        conn.execute("VACUUM;") 
        print("Closing database connection...")
    print("Renaming database file to it's hash...")
    copy_to_hash(DB_TRANSFORM_PATH, OUTPUT_PATH, "db")
    print("Database transformation completed successfully.")
    

def transform_audio_to_zip():
    print("Starting transformation of audio files to ZIP...")
    for hsk in range(1, 7):
        path = transform_hsk_to_zip(
            source_dir=Path(DATA_PATH) / f"input/audio/",
            zip_folder=f"audio",
            output_zip=TRANSFORM_PATH/f"hsk{hsk}.zip", 
            file_check=lambda target_tag: f"hsk{hsk}" in target_tag and "slow" not in target_tag
        )
        copy_to_hash(path, OUTPUT_PATH, "zip")
    for folder in HSK7_FOLDERS:
        path = transform_hsk_to_zip(
            source_dir=Path(DATA_PATH) / f"input/audio/hsk7/{folder}",
            zip_folder=f"audio/hsk7/{folder}",
            output_zip=TRANSFORM_PATH/f"hsk7_{folder}.zip", 
            file_check=lambda target_tag: "slow" not in target_tag
        )
        copy_to_hash(path, OUTPUT_PATH, "zip")
    

def transform_hsk_to_zip(source_dir, zip_folder, output_zip, file_check):
    print(f"Creating ZIP archive at {output_zip}...")
    output_zip.parent.mkdir(parents=True, exist_ok=True)

    matched_files = []

    for file_path in source_dir.rglob("*"):
        if not file_path.is_file():
            continue

        if file_path.resolve() == output_zip.resolve():
            continue

        name_lower = file_path.name.lower()
        if file_check(name_lower):
            matched_files.append(file_path)

    # Sort deterministically by normalized relative path string
    matched_files.sort(key=lambda p: p.relative_to(source_dir).as_posix())

    with zipfile.ZipFile(output_zip, mode="w", compression=zipfile.ZIP_STORED) as zf:
        for file_path in matched_files:
            rel_posix = file_path.relative_to(source_dir).as_posix()
            arcname = f"{zip_folder}/{rel_posix}"
            zf.write(file_path, arcname=arcname)
            add_file_dict_entry(output_zip, arcname)

    return output_zip


def create_hsk_db(conn):
    cursor = conn.cursor()
    cursor.execute("DROP TABLE IF EXISTS SENTENCE;")
    cursor.execute("DROP TABLE IF EXISTS WORD;")
    cursor.execute("""
    CREATE TABLE 
        SENTENCE (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            difficulty INTEGER,
            topic TEXT,
            audio_file TEXT,
            sentence TEXT NOT NULL, 
            latin TEXT, /* pinyin */ 
            translation TEXT NOT NULL
        )
    ;""")
    cursor.execute("""
    CREATE TABLE 
        WORD (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            sentence_id INTEGER NOT NULL,
            word_index INTEGER NOT NULL,
            word TEXT NOT NULL, 
            latin TEXT, /* pinyin */ 
            translation TEXT NOT NULL,
            FOREIGN KEY (sentence_id) REFERENCES SENTENCE(id)
        )
    ;""")

    cursor.execute("CREATE INDEX idx_sentence_difficulty ON SENTENCE(difficulty);")
    cursor.execute("CREATE INDEX idx_hsk_words_sentence_id ON WORD(sentence_id);")

def insert_into_hsk_db(conn):
    import pandas as pd

    df = pd.read_json(JSONL_PATH, lines=True, engine='pyarrow')

    cursor = conn.cursor()
    for _, row in df.iterrows():
        if not row['translation'] or 'en' not in row['translation']:
            print(f"Skipping row due to missing English translation: {row}")
            continue
        cursor.execute("""
            INSERT INTO SENTENCE (difficulty, topic, audio_file, sentence, latin, translation)
            VALUES (?, ?, ?, ?, ?, ?);
        """, (row['hsk_level'], row['topic'], row['audio_normal'], row['chinese'], row['pinyin'], row['translation']['en']))

        sentence_id = cursor.lastrowid

        for index, word in enumerate(row['tokens']):
            cursor.execute("""
                INSERT INTO WORD (sentence_id, word_index, word, latin, translation)
                VALUES (?, ?, ?, ?, ?);
            """, (sentence_id, index, word['word'], word.get('pinyin'), word.get('gloss_en')))

def copy_to_hash(input_path: str, output_path: str, file_extension: str) -> str:
    import hashlib
    import os
    sha256 = hashlib.sha256()

    with open(input_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            sha256.update(chunk)

    file_hash = sha256.hexdigest()
    file_name = f"{file_hash}.{file_extension}"
    hashed_path = os.path.join(output_path, file_name)

    shutil.copy2(input_path, hashed_path)
    rename_dict_file_to_hash(input_path, file_name)
    print(f"Files copied to: {hashed_path}")
    return hashed_path


if __name__ == "__main__":
    convert_all()
