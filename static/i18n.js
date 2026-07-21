(() => {
  'use strict';

  const STORAGE_KEY = 'dub_ui_language';
  const SUPPORTED = new Set(['vi', 'en']);

  // The HTML remains the source of truth. These maps translate the original
  // text/attribute value, so existing form structure does not need to be
  // duplicated for every locale.
  const en = {
    'Upload, lồng tiếng và theo dõi pipeline trong một workspace gọn nhẹ.': 'Upload, dub, and monitor the pipeline in one compact workspace.',
    'Lịch sử': 'History',
    'Cài đặt nâng cao': 'Advanced settings',
    'Load lại job cũ để xem output/log/metadata, hoặc resume job fail từ file trung gian đã có.': 'Load a previous job to inspect outputs, logs, and metadata, or resume a failed job from existing intermediate files.',
    'Khi resume job dùng LLM mà API key cũ không được lưu, nhập lại API key ở form trước khi bấm Resume. Resume sẽ dùng lại uploads/workdir cũ và chỉ chạy lại pass cần thiết.': 'API keys are not stored. Before resuming an LLM job, enter the key again in the form. Resume reuses the existing uploads/workdir and reruns only the required passes.',
    'Chưa tải job history.': 'Job history has not been loaded.',
    'Chọn Load ở một job để xem thông tin.': 'Select Load on a job to view its details.',
    'Tệp đầu vào': 'Input files',
    'Thiết lập': 'Settings',
    'Lưu cấu hình và thư viện voice vào trình duyệt. API key và các file upload khác không được lưu.': 'Save settings and the voice library in this browser. API keys and other uploaded files are not stored.',
    'Video, phụ đề & giọng mẫu': 'Video, subtitles, and reference voices',
    'Batch nhiều video/subtitle': 'Batch multiple videos/subtitles',
    'Dùng trực tiếp subtitle đã dịch/mark; vẫn cho phép LLM rewrite câu quá dài': 'Use translated/tagged subtitles directly while still allowing the LLM to rewrite overlong lines',
    'Dùng vi, Khmer (km), Myanmar/Burmese (my), en hoặc th. Khmer/Myanmar có prompt và bộ đếm speech-unit riêng.': 'Use vi, Khmer (km), Myanmar/Burmese (my), en, or th. Khmer/Myanmar use dedicated prompts and speech-unit counters.',
    'Ngôn ngữ của nội dung subtitle trước khi dịch. Chọn auto để LLM tự nhận diện, hoặc chọn English (en), Chinese (zh)…': 'Language of the subtitle text before translation. Choose auto for LLM detection, or select English (en), Chinese (zh), and so on.',
    'Ngân sách speech-unit mỗi giây. Tiếng Việt khuyên 4.0–4.8; Khmer/Myanmar nên bắt đầu 3.6–4.0 để rewrite sớm hơn.': 'Speech-unit budget per second. Use 4.0–4.8 for Vietnamese; start at 3.6–4.0 for Khmer/Myanmar to trigger rewriting earlier.',
    'Các file được ghép theo tên không có phần mở rộng, ví dụ': 'Files are paired by their names without extensions, for example',
    'với': 'with',
    ', rồi chạy tuần tự để tránh quá tải GPU.': ', then processed sequentially to avoid overloading the GPU.',
    'Chưa chọn default reference voice.': 'No default reference voice selected.',
    'Xóa default voice': 'Clear default voice',
    'Video gốc. Nên dùng mp4/h264 để mux nhanh bằng stream copy.': 'Source video. MP4/H.264 is recommended for fast stream-copy muxing.',
    'Upload file có sẵn hoặc để faster-whisper tự nghe audio trong video và tạo SRT.': 'Upload an existing subtitle or let faster-whisper transcribe the video audio into SRT.',
    'Hỗ trợ .srt/.vtt và .ass basic. Không bắt buộc khi chọn Whisper.': 'Supports SRT/VTT and basic ASS. Optional when Whisper is selected.',
    'Chạy local bằng': 'Runs locally with',
    '. Lần đầu model sẽ được tải về cache; model càng lớn càng chính xác nhưng cần nhiều VRAM/RAM hơn.': '. The model is downloaded to cache on first use; larger models are usually more accurate but require more VRAM/RAM.',
    'Để trống để Whisper tự nhận diện; hoặc nhập vi, zh, en, ja, th…': 'Leave empty for automatic detection, or enter vi, zh, en, ja, th, and so on.',
    'GPU thường dùng float16; CPU thường dùng int8; default để CTranslate2 tự chọn.': 'Use float16 on most GPUs and int8 on CPU; default lets CTranslate2 decide.',
    'Bỏ các khoảng im lặng trước khi nhận dạng, thường nên bật.': 'Removes silent regions before recognition; normally keep this enabled.',
    'Gợi ý ngôn ngữ, tên riêng và thuật ngữ để Whisper chép chính xác hơn; không dùng để gắn speaker.': 'Hint language, names, and terminology for better transcription; this does not assign speakers.',
    'Ví dụ: Tên nhân vật: Tiểu Tuệ, Thẩm Trú. Nội dung là phim hiện đại tiếng Trung.': 'Example: Character names: Xiao Hui, Shen Zhu. The content is a modern Chinese drama.',
    'Tự gắn': 'Automatically assign',
    '… bằng LLM': '… with an LLM',
    'LLM suy luận speaker từ transcript, Character map và bối cảnh rồi chỉ chọn trong các voice ref đã upload. Cần chọn OpenAI, Gemini hoặc CLIProxyAPI. Đây không phải diarization âm học nên nên kiểm tra file tagged SRT trước khi xuất bản.': 'The LLM infers speakers from the transcript, character map, and context, and may only select uploaded voice references. OpenAI, Gemini, or CLIProxyAPI is required. This is not acoustic diarization, so review the tagged SRT before publishing.',
    'Để trống sẽ dùng prompt mặc định. Nội dung nhập tại đây được nối thêm để mô tả nhân vật hoặc quy tắc chuyển lượt thoại.': 'Leave empty to use the built-in prompt. Additional text can describe characters or dialogue-turn rules.',
    'Ví dụ: male_1 là Minh, female_1 là Lan. Các câu gọi ‘anh Minh’ thường do Lan nói. Người dẫn chuyện dùng male_2.': 'Example: male_1 is Minh and female_1 is Lan. Lines addressing Minh are usually spoken by Lan. The narrator uses male_2.',
    'Giọng mặc định cho phụ đề không có tag hoặc khi không tìm được fallback theo giới tính. Multi-speaker reference bên dưới được ưu tiên khi có tag [male_N]/[female_N].': 'Default voice for untagged subtitles or when no gender fallback exists. Named references take priority for [male_N]/[female_N] tags.',
    'Transcript CHÍNH XÁC của default reference audio. Nếu không chắc chính xác 100%, để trống và dùng clone mode reference.': 'Exact transcript of the default reference audio. If it is not fully accurate, leave it empty and use reference clone mode.',
    'Transcript đúng từng chữ của audio mẫu, nếu có': 'Exact transcript of the reference audio, if available',
    'Chọn nhiều file rồi đặt tên': 'Select multiple files and name them',
    '… Tag đầu mỗi phụ đề sẽ chọn đúng giọng. Ví dụ': '… The leading subtitle tag selects the matching voice. For example,',
    'không tồn tại sẽ dùng': 'falls back to',
    'Thêm voice refs': 'Add voice references',
    'Chưa chọn multi-speaker reference.': 'No multi-speaker reference selected.',
    '2. LLM dịch/adapt / auto rewrite': '2. LLM translation/adaptation and auto rewrite',
    'Provider = none sẽ đọc trực tiếp text trong SRT/translation JSON. OpenAI, Gemini hoặc CLIProxyAPI sẽ tự dịch và rewrite câu quá dài. Với tiếng Việt, pipeline tự chuyển số 0-9 thành chữ trước khi TTS. Nếu dịch Trung → Việt, nên điền Context + Character map để khóa bối cảnh, giới tính và xưng hô.': 'Provider = none uses text directly from SRT/translation JSON. OpenAI, Gemini, or CLIProxyAPI translates and rewrites overlong lines. For Vietnamese, digits are converted to words before TTS. For Chinese-to-Vietnamese translation, provide Context and Character map to preserve context, gender, and forms of address.',
    'Chọn OpenAI, Gemini hoặc CLIProxyAPI để tự dịch và batch rewrite câu quá dài. Chọn none để dùng nguyên subtitle hoặc translation JSON.': 'Choose OpenAI, Gemini, or CLIProxyAPI for translation and batch rewriting. Choose none to use subtitle or translation JSON text unchanged.',
    'OpenAI ví dụ gpt-5-mini; Gemini ví dụ gemini-2.5-flash; CLIProxyAPI dùng đúng model ID mà endpoint /v1/models trả về.': 'For example, use gpt-5-mini with OpenAI or gemini-2.5-flash with Gemini. For CLIProxyAPI, use a model ID returned by /v1/models.',
    'Key chỉ truyền vào env của process job, file run_config.safe.json sẽ che bằng ***. CLIProxyAPI không bật xác thực có thể để trống.': 'The key is passed only through the job process environment and is redacted in run_config.safe.json. Leave it empty when CLIProxyAPI authentication is disabled.',
    'OpenAI, Gemini hoặc CLIProxyAPI token': 'OpenAI, Gemini, or CLIProxyAPI token',
    'Endpoint OpenAI-compatible của CLIProxyAPI, thường là http://127.0.0.1:8317/v1. Giữ /v1 ở cuối URL.': 'OpenAI-compatible CLIProxyAPI endpoint, usually http://127.0.0.1:8317/v1. Keep /v1 at the end.',
    'Ví dụ vi/en/th. Prompt mặc định tối ưu tốt nhất cho tiếng Việt vì max_words_hint ≈ số âm tiết/từ.': 'For example vi/en/th. The default prompt is most optimized for Vietnamese, where max_words_hint approximates syllables/words.',
    'Số segment gửi trong một lần gọi LLM. Khuyên dùng 10–15 cho video short; giảm xuống 5–8 nếu LLM hay lỗi JSON.': 'Number of segments per LLM call. Use 10–15 for short videos, or 5–8 if the model often returns invalid JSON.',
    'Translation JSON/SRT đã dịch sẵn': 'Pre-translated JSON/SRT',
    'Nhận JSON hoặc SRT/VTT/ASS có tag [male_1]/[female_1] ở đầu câu. Tag được dùng để chọn voice và bị loại trước khi TTS đọc.': 'Accepts JSON or SRT/VTT/ASS with a leading [male_1]/[female_1] tag. Tags select voices and are removed before TTS.',
    'Translation context / bối cảnh câu chuyện': 'Translation/story context',
    'Đưa bối cảnh vào prompt dịch và prompt rewrite. Dùng để nói rõ ai là nam/nữ, quan hệ nhân vật, thời điểm, nghề nghiệp, giọng văn, tóm tắt đoạn trước. Rất quan trọng với tiếng Trung vì đại từ dễ mơ hồ.': 'Adds story context to translation and rewrite prompts: character gender, relationships, time, occupation, tone, and prior events. This is especially important for ambiguous Chinese pronouns.',
    'File .txt/.json/.md chứa tóm tắt cốt truyện, danh sách nhân vật, timeline, quan hệ. Text nhập trong UI được ưu tiên hơn file upload.': 'TXT/JSON/MD containing a story summary, characters, timeline, and relationships. Text entered in the UI takes priority.',
    'Glossary / xưng hô / tên riêng': 'Glossary, forms of address, and names',
    'Dùng để khóa cách dịch tên riêng, xưng hô, thuật ngữ. Ví dụ: 师父 = sư phụ; 少爷 = thiếu gia.': 'Locks translations for names, forms of address, and terminology. Example: 师父 = master; 少爷 = young master.',
    'Character map / khóa giới tính & xưng hô': 'Character map / lock gender and address',
    'Quan trọng khi dịch Trung → Việt. Khóa gender để LLM không đổi anh ấy/cô ấy. Nếu không chắc giới tính, app sẽ yêu cầu dùng tên/chức danh thay vì đoán đại từ.': 'Important for Chinese-to-Vietnamese translation. Lock gender so the LLM does not swap pronouns. When gender is uncertain, use names/titles instead of guessing.',
    'File .txt/.json/.md chứa danh sách nhân vật, giới tính, cách gọi và quan hệ. Text nhập trong UI được ưu tiên hơn file upload.': 'TXT/JSON/MD containing characters, genders, forms of address, and relationships. Text entered in the UI takes priority.',
    'Nếu vừa nhập glossary text vừa upload file, text trong UI sẽ được ưu tiên.': 'If both glossary text and a file are provided, text entered in the UI takes priority.',
    'Prompt này được append vào prompt mặc định. Dùng để chỉnh genre, xưng hô, mức độ rút gọn, văn phong.': 'Appended to the default prompt to customize genre, address, compression, and writing style.',
    'Ví dụ: Văn phong tiên hiệp, xưng hô ta/ngươi, câu thoại cực ngắn, không dùng từ hiện đại.': 'Example: Xianxia style, period-appropriate forms of address, very short dialogue, no modern terms.',
    'Dùng riêng khi TTS đo được câu quá dài. Khuyên viết quy tắc cắt: bỏ trạng ngữ, giữ ý đe dọa, giữ tên riêng.': 'Used when measured TTS is too long. Describe trimming priorities, such as removing modifiers while keeping threats and names.',
    'Ví dụ: Khi quá dài, ưu tiên giữ ý đe dọa và quan hệ nhân vật, cắt trạng ngữ trước.': 'Example: When too long, preserve threats and character relationships; remove modifiers first.',
    'voxcpm dùng clone giọng/ref voice. edge dùng Microsoft Edge online TTS qua package edge-tts, nhanh và ổn định nhưng không clone giọng. command dùng wrapper CLI riêng của bạn.': 'voxcpm clones uploaded voices; edge uses fast online Microsoft Neural voices without cloning; command invokes your own CLI wrapper.',
    'Model Hugging Face hoặc path local. Mặc định openbmb/VoxCPM2.': 'Hugging Face model ID or local path. Defaults to openbmb/VoxCPM2.',
    'Bắt buộc khi chọn command. Placeholder: {text_file}, {out_wav}, {speaker}, {text}.': 'Required for the command backend. Placeholders: {text_file}, {out_wav}, {speaker}, {text}.',
    'Edge TTS không dùng reference voice, nhưng nhanh và thường đọc tiếng Việt/số ổn hơn. Cài bằng': 'Edge TTS does not use reference voices, but it is fast and often handles Vietnamese and numbers more reliably. Install with',
    'Xem danh sách voice mà edge-tts hỗ trợ, tìm theo locale như': 'Browse edge-tts voices and filter by locales such as',
    '. Chọn voice rồi bấm dùng làm voice chính hoặc fallback.': '. Select a voice as the primary or fallback voice.',
    'Chưa tải danh sách voice.': 'Voice list has not been loaded.',
    'Tên voice của edge-tts. Tiếng Việt thường dùng vi-VN-HoaiMyNeural hoặc vi-VN-NamMinhNeural. Có thể kiểm tra bằng command: edge-tts --list-voices | grep vi-VN': 'edge-tts voice name. Common Vietnamese voices are vi-VN-HoaiMyNeural and vi-VN-NamMinhNeural. Inspect them with: edge-tts --list-voices | grep vi-VN',
    'Tốc độ nói theo phần trăm, ví dụ +0%, -10%, +15%. Với dubbing nên để +0% hoặc +5%, pipeline sẽ fit bằng atempo nếu cần.': 'Speaking rate percentage, such as +0%, -10%, or +15%. For dubbing, keep +0% or +5%; the pipeline applies atempo if required.',
    'Âm lượng voice trước khi mix, ví dụ +0%, -10%, +20%. Thường giữ +0%, loudnorm sẽ xử lý sau.': 'Voice volume before mixing, such as +0%, -10%, or +20%. Usually keep +0%; loudnorm runs later.',
    'Cao độ voice, ví dụ +0Hz, -5Hz, +3Hz. Đổi quá nhiều sẽ nghe giả.': 'Voice pitch, such as +0Hz, -5Hz, or +3Hz. Large changes sound unnatural.',
    'Nếu Edge TTS bị No audio was received với voice chính, app sẽ thử voice fallback. Tiếng Việt nên dùng voice còn lại: NamMinh hoặc HoaiMy.': 'If the primary Edge voice returns No audio was received, the app retries with this fallback voice.',
    'Số lần thử lại khi Edge TTS trả NoAudioReceived hoặc mạng chập chờn. Khuyên 4–6.': 'Retry count for NoAudioReceived or intermittent network failures. Recommended: 4–6.',
    'Độ trễ tăng dần giữa các lần retry. Khuyên 2–4 giây để tránh throttle từ Edge service.': 'Increasing delay between retries. Recommended: 2–4 seconds to avoid throttling.',
    'Khoảng nghỉ tối thiểu giữa hai request Edge TTS. Nếu nhiều câu lỗi NoAudioReceived, tăng lên 1.5–3 giây.': 'Minimum pause between Edge TTS requests. Increase to 1.5–3 seconds when many lines fail.',
    'Guidance scale của VoxCPM. Khuyên 2.0. Nếu clone giọng dao động, thử 2.2–2.6; quá cao có thể artifact.': 'VoxCPM guidance scale. Recommended: 2.0. Try 2.2–2.6 for unstable cloning; excessive values may introduce artifacts.',
    'Số bước inference. Khuyên 12–20 khi cần ổn định giọng hơn; 10 nhanh hơn nhưng có thể dao động nhiều hơn.': 'Inference steps. Use 12–20 for greater voice stability; 10 is faster but may vary more.',
    'Seed cố định trước mỗi lần sinh. Giúp giảm biến thiên timbre giữa các câu. Để -1 nếu muốn tắt seeding.': 'Fixed seed before each generation to reduce timbre variation. Use -1 to disable seeding.',
    'reference: chỉ dùng reference_wav_path, ổn nếu không có transcript. hifi: dùng cả reference_wav_path + prompt_wav_path + prompt_text, chỉ nên dùng khi reference text chính xác. auto: reference, cộng prompt nếu có reference text.': 'reference uses only reference_wav_path. hifi also uses prompt_wav_path and prompt_text and requires an exact transcript. auto adds the prompt only when reference text exists.',
    "Thêm instruction cố định 'same speaker as reference audio' vào mọi câu, giúp giảm đổi giọng giữa các segment.": "Adds a fixed 'same speaker as reference audio' instruction to every line to reduce voice drift.",
    'Tự chuyển reference audio về WAV mono 16k + loudnorm. Nên bật để voice embedding ổn định hơn, nhất là mp3/m4a.': 'Converts reference audio to 16 kHz mono WAV with loudnorm. Recommended for stable embeddings, especially from MP3/M4A.',
    'Bật nếu bản VoxCPM hỗ trợ và audio có noise/artifact. Tốn thêm tài nguyên.': 'Enable when supported by VoxCPM and the audio has noise/artifacts. Uses additional resources.',
    "Bản mới prepend style này vào text theo cú pháp VoxCPM '(...)text'. Dùng mô tả ngắn, ổn định; đừng đổi giới tính/tuổi nếu khác reference.": "Prepends this style using VoxCPM '(...)text' syntax. Keep it short and consistent; do not conflict with the reference gender/age.",
    'Preset mặc định phù hợp video short Trung Quốc: segment ngắn, tránh gộp quá dài, ưu tiên rewrite trước khi ép tốc độ.': 'Defaults target fast Chinese short videos: short segments, conservative merging, and rewriting before aggressive speed-up.',
    'Gộp cue liền nhau nếu gap nhỏ và câu trước chưa kết thúc mạnh. Video short nên dùng 150–250ms; quá cao dễ gộp nhiều lượt thoại thành một câu rất dài.': 'Merge adjacent cues when the gap is small and the previous line has no strong ending. Use 150–250 ms for short videos.',
    'Giới hạn độ dài một segment trước khi gửi TTS. Khuyên 3000–4500ms cho VoxCPM2; tránh đoạn 10–20s khiến model sinh thiếu hoặc trim sai.': 'Maximum segment duration before TTS. Recommended: 3000–4500 ms for VoxCPM2; avoid 10–20 second segments.',
    'Giới hạn số cue subtitle được gộp vào một segment. Khuyên 2–3 cho video thoại nhanh; tăng nếu subtitle bị cắt vụn nhưng cùng một câu thật.': 'Maximum subtitle cues merged into one segment. Recommended: 2–3 for fast dialogue.',
    'Giới hạn số ký tự tiếng Trung nguồn trong một segment. Khuyên 30–45. Tham số này chống lỗi gộp quá dài khi phụ đề không có dấu câu.': 'Maximum source characters per segment. Recommended: 30–45 for Chinese text without reliable punctuation.',
    'Khoảng đệm an toàn trước câu kế tiếp. Khuyên 120–180ms để tránh chồng thoại.': 'Safety gap before the next line. Recommended: 120–180 ms to avoid overlap.',
    'Cho phép câu mượn khoảng trống sau subtitle gốc. Khuyên 450–700ms; tăng quá cao dễ cảm giác lệch hình.': 'Allows speech to borrow following silence. Recommended: 450–700 ms; excessive extension may feel out of sync.',
    'Ước lượng số từ/âm tiết mỗi giây để LLM biết câu nên ngắn bao nhiêu. Tiếng Việt khuyên 4.0–4.8.': 'Estimated words/syllables per second used by the LLM length budget. Recommended for Vietnamese: 4.0–4.8.',
    'Nếu TTS chỉ dài hơn nhẹ, speed up tới mức này trước khi rewrite. Khuyên 1.12–1.18.': 'Maximum normal speed-up before rewriting. Recommended: 1.12–1.18.',
    'Sau batch rewrite vẫn dài, có thể speed up tới mức này. Khuyên 1.25–1.35; cao hơn nghe gấp.': 'Emergency speed-up after batch rewriting. Recommended: 1.25–1.35.',
    'Số vòng batch rewrite cho các câu fail duration. Khuyên 2; dùng 3 nếu muốn ít force speed hơn.': 'Batch rewrite rounds for lines that exceed duration. Recommended: 2; use 3 to reduce forced speed-up.',
    'Ép fit bằng atempo dù vượt emergency. Chỉ bật khi muốn tự động ra video bằng mọi giá.': 'Force atempo beyond the emergency limit. Enable only when producing a video automatically is more important than audio quality.',
    '5. Audio mix / background separation': '5. Audio mixing and background separation',
    'Muốn giữ nhạc nền/SFX nhưng bỏ giọng Trung gốc, chọn Demucs no-vocals. Cách này tốt hơn việc chỉ hạ âm lượng toàn bộ audio gốc.': 'To keep music/SFX while removing original dialogue, choose Demucs no-vocals instead of lowering the entire original track.',
    'duck: giảm tiếng gốc khi dub nói; lower_original: giảm cả track gốc; replace: bỏ audio gốc; separate_background: dùng Demucs tách no-vocals từ video cũ rồi mix với dub; background_file: dùng file no-vocals bạn upload.': 'duck lowers original audio while dubbing speaks; lower_original lowers the full track; replace removes original audio; separate_background uses Demucs; background_file uses an uploaded no-vocals track.',
    'Âm lượng nhạc nền/no-vocals hoặc audio gốc. Với Demucs/background file khuyên 0.65–0.9; với duck/lower original khuyên 0.2–0.45 nếu còn voice gốc.': 'Background/no-vocals or original-track volume. Recommended: 0.65–0.9 for separated background, 0.2–0.45 when original voices remain.',
    'Model dùng cho mix mode separate_background. htdemucs là mặc định cân bằng chất lượng/tốc độ. Cần cài: pip install demucs.': 'Model for separate_background mode. htdemucs balances quality and speed. Requires: pip install demucs.',
    'Demucs device': 'Thiết bị Demucs',
    'Thiết bị chạy Demucs. GPU nhanh hơn; nếu gặp CUDA out of memory thì đổi sang CPU.': 'Device for Demucs. GPU is faster; switch to CPU if CUDA runs out of memory.',
    'Tùy chọn. Dùng khi bạn đã tự tách nhạc nền bằng UVR/Demucs ngoài app. Chọn mix mode background_file để dùng file này.': 'Optional pre-separated background from UVR/Demucs. Select background_file mode to use it.',
    'Sau khi job xong, tải video output và subtitle mới tại đây. Subtitle actual timing khớp audio dub; original timing giữ timing phụ đề gốc.': 'After completion, download the video and new subtitles here. Actual timing follows dubbed audio; original timing preserves source subtitle boundaries.',
    'Original end, available end và actual audio end được vẽ riêng để phát hiện câu bị dãn hoặc chạm câu sau.': 'Original end, available end, and actual audio end are drawn separately to reveal extended or overlapping lines.',
    'subtitle gốc': 'original subtitle',
    'audio thực tế': 'actual audio',
    'cần review': 'needs review'
  };

  en[`Ví dụ:
Bối cảnh: nữ chính Tiểu Tuệ chuyển đến Đồng Lý sau biến cố của bố. Bố là bác sĩ nam. Chị Vương là phụ nữ lớn tuổi, bạn/đồng đội cũ của gia đình. Thẩm Trú là nam. Không đổi Thẩm Trú thành cô ấy. Văn phong hiện đại, đời thường, câu ngắn để lồng tiếng.`] = `Example:
Context: The heroine Xiao Hui moves to Tongli after her father's accident. Her father is a male doctor. Sister Wang is an older woman and a former family friend/teammate. Shen Zhu is male. Do not refer to Shen Zhu as female. Use modern, conversational, concise dubbing dialogue.`;
  en[`Ví dụ:
小慧 = Tiểu Tuệ | female | xưng hô: con/cô bé | không dịch thành anh ấy
沈驻 = Thẩm Trú | male | xưng hô: anh ấy/anh ta
王姐 = chị Vương | female | người lớn tuổi hơn, xưng chị/em
父亲/爸爸 = bố | male | xưng bố/con
他 nếu không rõ người chỉ tới ai: dùng tên riêng hoặc 'người đó', không đoán anh ấy/cô ấy`] = `Example:
小慧 = Xiao Hui | female | address as daughter/young woman | never use male pronouns
沈驻 = Shen Zhu | male | use he/him
王姐 = Sister Wang | female | older woman
父亲/爸爸 = father | male
When 他 is ambiguous, use the character's name or “that person” instead of guessing gender.`;

  const vi = {
    'Job history / resume': 'Lịch sử / tiếp tục job',
    'Resume stage': 'Giai đoạn tiếp tục',
    'retry TTS / failed lines': 'thử lại TTS / câu lỗi',
    'resume mix/background separation': 'tiếp tục mix / tách nền',
    'resume mux only': 'chỉ tiếp tục mux',
    'resume translation': 'tiếp tục dịch',
    'Refresh jobs': 'Làm mới danh sách',
    'Resume selected': 'Tiếp tục job đã chọn',
    'Created': 'Ngày tạo',
    'Files': 'Tệp',
    'Actions': 'Thao tác',
    'Loaded job details': 'Chi tiết job đã tải',
    'New dubbing job': 'Job lồng tiếng mới',
    'Saved settings': 'Cấu hình đã lưu',
    'Save settings': 'Lưu cấu hình',
    'Load settings': 'Tải cấu hình',
    'Export JSON': 'Xuất JSON',
    'Import JSON': 'Nhập JSON',
    'Clear saved': 'Xóa cấu hình đã lưu',
    'Video file': 'Tệp video',
    'Subtitle source': 'Nguồn phụ đề',
    'Upload subtitle file': 'Tải lên tệp phụ đề',
    'Generate from video (Whisper)': 'Tạo từ video (Whisper)',
    'Subtitle file': 'Tệp phụ đề',
    'Whisper transcription': 'Nhận dạng bằng Whisper',
    'Source language': 'Ngôn ngữ nguồn',
    'Translation source language': 'Ngôn ngữ nguồn để dịch',
    'Device': 'Thiết bị',
    'Compute type': 'Kiểu tính toán',
    'Beam size': 'Kích thước beam',
    'VAD filter': 'Bộ lọc VAD',
    'Whisper initial prompt': 'Prompt ban đầu cho Whisper',
    'Custom speaker-tag prompt': 'Prompt gắn speaker tùy chỉnh',
    'Default reference voice/audio': 'Giọng/audio tham chiếu mặc định',
    'Default reference text': 'Transcript tham chiếu mặc định',
    'Multi-speaker voice references': 'Giọng tham chiếu nhiều speaker',
    'Provider': 'Nhà cung cấp',
    'Model': 'Mô hình',
    'API key / proxy token': 'API key / proxy token',
    'Target language': 'Ngôn ngữ đích',
    'LLM batch size': 'Kích thước batch LLM',
    'Upload context file': 'Tải tệp bối cảnh',
    'Upload character map file': 'Tải tệp character map',
    'Upload glossary file': 'Tải tệp thuật ngữ',
    'Custom translate/adapt prompt': 'Prompt dịch/adapt tùy chỉnh',
    'Custom rewrite-shorter prompt': 'Prompt rút gọn tùy chỉnh',
    'TTS backend': 'Backend TTS',
    'Python voxcpm package': 'Gói Python voxcpm',
    'Custom CLI command': 'Lệnh CLI tùy chỉnh',
    'VoxCPM model/path': 'Mô hình/đường dẫn VoxCPM',
    'Custom TTS command': 'Lệnh TTS tùy chỉnh',
    'Edge TTS settings': 'Thiết lập Edge TTS',
    'Edge voice browser': 'Trình duyệt giọng Edge',
    'Load voices': 'Tải danh sách giọng',
    'Refresh': 'Làm mới',
    'Voice': 'Giọng',
    'Gender': 'Giới tính',
    'Use': 'Sử dụng',
    'Edge voice': 'Giọng Edge',
    'Edge rate': 'Tốc độ Edge',
    'Edge volume': 'Âm lượng Edge',
    'Edge pitch': 'Cao độ Edge',
    'Edge fallback voice': 'Giọng Edge dự phòng',
    'Edge retries': 'Số lần thử lại Edge',
    'Retry delay sec': 'Độ trễ thử lại (giây)',
    'Request delay sec': 'Độ trễ request (giây)',
    'Clone mode': 'Chế độ clone',
    'reference only': 'chỉ reference',
    'hi-fi reference + prompt': 'reference hi-fi + prompt',
    'prompt continuation only': 'chỉ tiếp nối prompt',
    'no clone': 'không clone',
    'Strict voice lock': 'Khóa giọng nghiêm ngặt',
    'Preprocess ref': 'Tiền xử lý reference',
    'Load denoiser': 'Tải denoiser',
    'Voice description/style': 'Mô tả/phong cách giọng',
    '4. Timing / fitting': '4. Timing / căn thời lượng',
    'Force fit': 'Ép khớp thời lượng',
    'Mix mode': 'Chế độ mix',
    'duck original when dub speaks': 'hạ tiếng gốc khi dub nói',
    'separate background/no-vocals with Demucs': 'tách nền/no-vocals bằng Demucs',
    'use uploaded background/no-vocals file': 'dùng tệp nền/no-vocals đã tải',
    'lower original full track': 'hạ toàn bộ track gốc',
    'replace original audio': 'thay audio gốc',
    'Background/original volume': 'Âm lượng nền/audio gốc',
    'Demucs model': 'Mô hình Demucs',
    'Upload background/no-vocals audio': 'Tải audio nền/no-vocals',
    'Start dubbing job': 'Bắt đầu lồng tiếng',
    'Stop': 'Dừng',
    'Progress': 'Tiến trình',
    'No job running': 'Chưa có job đang chạy',
    'Parse subtitle': 'Đọc phụ đề',
    'Merge cues': 'Gộp cue',
    'Translate/adapt': 'Dịch/adapt',
    'Prepare TTS': 'Chuẩn bị TTS',
    'TTS + trim + fit': 'TTS + cắt + căn thời lượng',
    'Build dub WAV': 'Tạo WAV lồng tiếng',
    'Mix final audio': 'Mix audio cuối',
    'Mux video': 'Mux video',
    'Done': 'Hoàn tất',
    'Live log': 'Log trực tiếp',
    'Outputs': 'Tệp đầu ra',
    'Visual timeline': 'Timeline trực quan',
    'Load timeline': 'Tải timeline',
    'Clear log': 'Xóa log',
    'Start': 'Bắt đầu',
    'Original end': 'Kết thúc gốc',
    'Available end': 'Kết thúc khả dụng',
    'Actual end': 'Kết thúc thực tế',
    'Over': 'Vượt',
    'Source': 'Nguồn',
    'Dub text': 'Lời lồng tiếng',
    'Status': 'Trạng thái',
    'Workspace panel': 'Bảng workspace',
    'Language': 'Ngôn ngữ',
    'Load': 'Tải',
    'Log': 'Log',
    'Primary': 'Chính',
    'Fallback': 'Dự phòng',
    'Output video': 'Video đầu ra',
    'Whisper subtitle (raw SRT)': 'Phụ đề Whisper (SRT thô)',
    'Speaker-tagged source SRT': 'SRT nguồn đã gắn speaker',
    'Dub WAV': 'WAV lồng tiếng',
    'Final audio': 'Audio cuối',
    'Background no-vocals': 'Nền không giọng',
    'Initial segments': 'Segment ban đầu',
    'Translated segments': 'Segment đã dịch',
    'Final segments': 'Segment cuối',
    'Timeline report': 'Báo cáo timeline',
    'Manual review SRT': 'SRT cần kiểm tra thủ công',
    'Dub subtitle SRT (actual timing)': 'SRT lồng tiếng (timing thực tế)',
    'Dub subtitle SRT (original timing)': 'SRT lồng tiếng (timing gốc)',
    'Translation template': 'Mẫu dịch',
    'Pipeline log': 'Log pipeline',
    'Run config': 'Cấu hình chạy',
    'suspect short': 'nghi bị thiếu'
  };

  const messages = {
    vi: {
      settings_saved: 'Đã lưu settings vào trình duyệt.',
      settings_and_voices_saved: 'Đã lưu settings và {count} voice vào trình duyệt.',
      settings_saved_voice_failed: 'Đã lưu settings nhưng không lưu được voice: {error}',
      settings_missing: 'Chưa có settings đã lưu.',
      settings_loaded: 'Đã tải {count} trường settings.',
      settings_and_voices_loaded: 'Đã tải {count} trường settings và {voiceCount} voice.',
      settings_exported: 'Đã xuất settings JSON.',
      settings_imported: 'Đã nhập và lưu {count} trường settings.',
      settings_cleared: 'Đã xóa settings đã lưu trong trình duyệt.',
      settings_and_voices_cleared: 'Đã xóa settings và thư viện voice trong trình duyệt.',
      default_voice_selected: 'Default voice: {name}',
      no_default_voice: 'Chưa chọn default reference voice.',
      indexeddb_unavailable: 'Trình duyệt không hỗ trợ IndexedDB.',
      voices_loading: 'Đang tải danh sách giọng từ edge-tts…',
      voices_found: 'Tìm thấy {count} giọng{locale}.',
      voices_failed: 'Không tải được danh sách giọng: {error}',
      voices_empty: 'Không có giọng phù hợp.',
      voice_primary: 'Đã chọn giọng Edge chính: {name}',
      voice_fallback: 'Đã chọn giọng Edge dự phòng: {name}',
      no_voice_refs: 'Chưa chọn multi-speaker reference.',
      invalid_voice: 'Tên giọng “{name}” không hợp lệ. Dùng male_1, female_1, male_2, …',
      duplicate_voice: 'Tên giọng bị trùng: {name}',
      upload_starting: 'Đang tải tệp lên và khởi chạy job…',
      uploading: 'đang upload',
      running: 'đang chạy',
      done: 'hoàn tất',
      batch_progress: 'Batch {current}/{total}: {name} {status}',
      batch_done: 'Đã hoàn tất {count} job trong batch.',
      batch_cancelled: 'Đã dừng batch sau {count}/{total} job.',
      batch_job_failed: 'Job {name} kết thúc với trạng thái {status}.',
      batch_pair_failed: 'Không tìm thấy subtitle ghép với: {names}. Hãy đặt video/sub cùng tên hoặc chọn số file bằng nhau.',
      duplicate_batch_name: 'Có nhiều subtitle cùng tên cơ sở: {name}',
      video_required: 'Cần chọn ít nhất một video.',
      subtitle_required: 'Cần chọn subtitle khi nguồn phụ đề là upload.',
      single_video_only: 'Tắt batch chỉ cho phép một video.',
      job_started: 'Đã chạy job {id}',
      failed: 'Thất bại: {error}',
      loading: 'Đang tải…',
      timeline_loading: 'Đang tải timeline…',
      final_not_ready: 'Các segment cuối chưa sẵn sàng.',
      timeline_not_ready: 'Timeline chưa sẵn sàng.',
      no_segments: 'Không có segment.',
      no_timeline: 'Không có dữ liệu timeline.',
      jobs_loading: 'Đang tải lịch sử job…',
      jobs_found: 'Tìm thấy {count} job.',
      jobs_failed: 'Không tải được job: {error}',
      jobs_empty: 'Chưa có job nào.',
      job_loaded: 'Đã tải job {id}.',
      job_load_failed: 'Không tải được job: {error}',
      resume_missing: 'Chưa chọn job để tiếp tục.',
      resuming: 'Đang tiếp tục job {id} từ {stage}.',
      resume_failed: 'Tiếp tục thất bại: {error}',
      no_outputs: 'Chưa có tệp đầu ra.',
      audio_over: 'audio dài hơn phụ đề gốc',
      over_available: 'vượt khoảng khả dụng/chạm câu sau',
      suspect_short: 'nghi bị thiếu',
      speaker_name_label: 'Tên speaker cho {name}',
      reference_transcript_placeholder: 'Transcript chính xác (không bắt buộc)',
      reference_text_label: 'Transcript tham chiếu cho {name}',
      remove_voice_ref: 'Xóa voice reference',
      voices_failed_help: 'Không tải được danh sách giọng. Kiểm tra cài đặt edge-tts và kết nối mạng.',
      parameter_help: 'Giải thích tham số: {text}'
    },
    en: {
      settings_saved: 'Settings saved in this browser.',
      settings_and_voices_saved: 'Saved settings and {count} voices in this browser.',
      settings_saved_voice_failed: 'Settings were saved, but voices could not be stored: {error}',
      settings_missing: 'No saved settings found.',
      settings_loaded: 'Loaded {count} settings fields.',
      settings_and_voices_loaded: 'Loaded {count} settings fields and {voiceCount} voices.',
      settings_exported: 'Settings JSON exported.',
      settings_imported: 'Imported and saved {count} settings fields.',
      settings_cleared: 'Saved browser settings cleared.',
      settings_and_voices_cleared: 'Saved settings and the browser voice library were cleared.',
      default_voice_selected: 'Default voice: {name}',
      no_default_voice: 'No default reference voice selected.',
      indexeddb_unavailable: 'This browser does not support IndexedDB.',
      voices_loading: 'Loading voices from edge-tts…',
      voices_found: 'Found {count} voices{locale}.',
      voices_failed: 'Could not load voice list: {error}',
      voices_empty: 'No matching voices.',
      voice_primary: 'Selected primary Edge voice: {name}',
      voice_fallback: 'Selected fallback Edge voice: {name}',
      no_voice_refs: 'No multi-speaker reference selected.',
      invalid_voice: 'Invalid voice name “{name}”. Use male_1, female_1, male_2, …',
      duplicate_voice: 'Duplicate voice name: {name}',
      upload_starting: 'Uploading files and starting the job…',
      uploading: 'uploading',
      running: 'running',
      done: 'done',
      batch_progress: 'Batch {current}/{total}: {name} {status}',
      batch_done: 'Completed {count} batch jobs.',
      batch_cancelled: 'Stopped the batch after {count}/{total} jobs.',
      batch_job_failed: 'Job {name} ended with status {status}.',
      batch_pair_failed: 'No subtitle match for: {names}. Use matching base names or select equal file counts.',
      duplicate_batch_name: 'Multiple subtitles have the same base name: {name}',
      video_required: 'Select at least one video.',
      subtitle_required: 'Select subtitles when subtitle source is upload.',
      single_video_only: 'Single mode accepts only one video.',
      job_started: 'Started job {id}',
      failed: 'Failed: {error}',
      loading: 'Loading…',
      timeline_loading: 'Loading timeline…',
      final_not_ready: 'Final segments are not ready.',
      timeline_not_ready: 'Timeline is not ready.',
      no_segments: 'No segments.',
      no_timeline: 'No timeline data.',
      jobs_loading: 'Loading job history…',
      jobs_found: 'Found {count} jobs.',
      jobs_failed: 'Could not load jobs: {error}',
      jobs_empty: 'No jobs yet.',
      job_loaded: 'Loaded job {id}.',
      job_load_failed: 'Could not load job: {error}',
      resume_missing: 'Select a job to resume.',
      resuming: 'Resuming job {id} from {stage}.',
      resume_failed: 'Resume failed: {error}',
      no_outputs: 'No output files yet.',
      audio_over: 'audio exceeds original subtitle',
      over_available: 'exceeds available window/next line',
      suspect_short: 'suspected truncation',
      speaker_name_label: 'Speaker name for {name}',
      reference_transcript_placeholder: 'Exact transcript (optional)',
      reference_text_label: 'Reference transcript for {name}',
      remove_voice_ref: 'Remove voice reference',
      voices_failed_help: 'Could not load voices. Check the edge-tts installation and network connection.',
      parameter_help: 'Parameter help: {text}'
    }
  };

  const originalText = new WeakMap();
  const originalAttributes = new WeakMap();
  const translatedAttributes = ['placeholder', 'data-tip', 'title', 'aria-label'];
  let locale = SUPPORTED.has(localStorage.getItem(STORAGE_KEY)) ? localStorage.getItem(STORAGE_KEY) : 'vi';
  let applying = false;

  function interpolate(value, params = {}) {
    return String(value).replace(/\{(\w+)\}/g, (_, key) => params[key] ?? '');
  }

  function lookup(source, targetLocale = locale) {
    if (targetLocale === 'en') return en[source] || source;
    return vi[source] || source;
  }

  function translateTextNode(node) {
    if (!originalText.has(node)) originalText.set(node, node.nodeValue);
    const sourceValue = originalText.get(node);
    const trimmed = sourceValue.trim();
    if (!trimmed) return;
    const translated = lookup(trimmed);
    const leading = sourceValue.match(/^\s*/)?.[0] || '';
    const trailing = sourceValue.match(/\s*$/)?.[0] || '';
    const next = `${leading}${translated}${trailing}`;
    if (node.nodeValue !== next) node.nodeValue = next;
  }

  function translateElementAttributes(element) {
    let saved = originalAttributes.get(element);
    if (!saved) {
      saved = {};
      originalAttributes.set(element, saved);
    }
    for (const attribute of translatedAttributes) {
      if (!element.hasAttribute?.(attribute)) continue;
      if (!(attribute in saved)) saved[attribute] = element.getAttribute(attribute);
      const next = lookup(saved[attribute]);
      if (element.getAttribute(attribute) !== next) element.setAttribute(attribute, next);
    }
  }

  function translate(root = document) {
    if (applying || !root) return;
    applying = true;
    try {
      if (root.nodeType === Node.TEXT_NODE) translateTextNode(root);
      if (root.nodeType === Node.ELEMENT_NODE) translateElementAttributes(root);
      const owner = root.nodeType === Node.DOCUMENT_NODE ? root.documentElement : root;
      const walker = document.createTreeWalker(owner, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          const parent = node.nodeType === Node.TEXT_NODE ? node.parentElement : node;
          if (parent?.closest?.('script, style')) return NodeFilter.FILTER_REJECT;
          return NodeFilter.FILTER_ACCEPT;
        }
      });
      let node = walker.currentNode;
      while (node) {
        if (node.nodeType === Node.TEXT_NODE) translateTextNode(node);
        else translateElementAttributes(node);
        node = walker.nextNode();
      }
      document.documentElement.lang = locale;
      const selector = document.getElementById('languageSelect');
      if (selector && selector.value !== locale) selector.value = locale;
    } finally {
      applying = false;
    }
  }

  function setLocale(nextLocale) {
    if (!SUPPORTED.has(nextLocale)) return;
    locale = nextLocale;
    localStorage.setItem(STORAGE_KEY, locale);
    translate(document);
    document.dispatchEvent(new CustomEvent('i18n:change', { detail: { locale } }));
  }

  function t(key, params = {}) {
    const value = messages[locale]?.[key] || messages.vi[key] || key;
    return interpolate(value, params);
  }

  window.I18n = { get locale() { return locale; }, setLocale, translate, t, lookup };

  const initialize = () => {
    document.getElementById('languageSelect')?.addEventListener('change', event => setLocale(event.target.value));
    translate(document);
    const observer = new MutationObserver(records => {
      if (applying) return;
      for (const record of records) {
        for (const node of record.addedNodes) translate(node);
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initialize, { once: true });
  else initialize();
})();
