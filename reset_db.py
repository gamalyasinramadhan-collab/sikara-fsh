import sqlite3
import os
import shutil

# 1. Hapus isi data di tabel bookings (mengembalikan database jadi 0)
conn = sqlite3.connect('database.db')
cursor = conn.cursor()
cursor.execute("DELETE FROM bookings")
# Reset auto-increment ID agar kembali dari 1
cursor.execute("DELETE FROM sqlite_sequence WHERE name='bookings'")
conn.commit()
conn.close()
print("✅ Database peminjaman berhasil di-reset menjadi 0!")

# 2. Hapus semua file PDF yang pernah di-upload di folder uploads
UPLOAD_FOLDER = 'uploads'
if os.path.exists(UPLOAD_FOLDER):
    for filename in os.listdir(UPLOAD_FOLDER):
        file_path = os.path.join(UPLOAD_FOLDER, filename)
        if os.path.isfile(file_path):
            os.unlink(file_path)
    print("✅ Semua file PDF lampiran berhasil dibersihkan!")