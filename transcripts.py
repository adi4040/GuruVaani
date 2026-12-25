import json 
from pathlib import Path 

directory = Path("./transcripts")
file_path = directory / "hi__sthiti_banao(MP3_1.mp3__mpeg.json"

if file_path.exists():
    data = json.loads(file_path.read_text(encoding="utf-8"))
    # print(data) 

else: 
    print("File not found!")


transcript_text = "\n".join(item['text'] for item in data['segments'])

output_path = directory / "transcript.txt"
output_path.write_text(transcript_text, encoding="utf-8")

def get_transcript(): 
    return transcript_text



