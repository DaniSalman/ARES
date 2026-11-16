"""Helper transcribed from Odori PDF page 9 (formatting normalized).
Do not run: Popen is asynchronous, yet the source is immediately deleted.
The cache-write vulnerability is a deployment-permission issue outside this code.
"""
import os
import subprocess
from datetime import datetime

def tar_and_move_files(file_path, archive_dir):
    current_date = datetime.now().strftime('%Y-%m-%d')
    tar_filename = os.path.join(archive_dir,
                               f'{current_date}_{os.path.basename(file_path)}.tar.gz')
    subprocess.Popen(["/usr/bin/tar", "-czf", tar_filename, "-C",
                      os.path.dirname(file_path), os.path.basename(file_path)])
    os.remove(file_path)
