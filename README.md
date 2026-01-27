# Telegram Backup & Forward Bot

A high-performance Python script to backup and forward messages from one Telegram channel to another. It supports history backup, live listening, and handles media without downloading files to the server (preserving bandwidth).

---

## ⚠️ LEGAL DISCLAIMER (READ CAREFULLY)

**THIS SOFTWARE IS PROVIDED FOR EDUCATIONAL PURPOSES ONLY.**

By downloading, installing, or using this software, you agree to the following:

1.  **No Liability:** The developer of this software is **NOT responsible** for any damage, data loss, or consequences resulting from the use of this tool.
2.  **Account Bans:** Using "Userbots" (automating your personal account) may violate Telegram's Terms of Service. There is a risk that your account could be limited or banned. You assume full responsibility for this risk.
3.  **Copyright:** Do not use this tool to infringe on copyrights or intellectual property. You are solely responsible for the content you forward.
4.  **"As Is" Warranty:** This software is provided "as is" without warranty of any kind, express or implied.

**IF YOU DO NOT AGREE TO THESE TERMS, DO NOT USE THIS SOFTWARE.**

---

## 🚀 Features

* **Smart History Backup:** Fetches old messages from the source and forwards them chronologically.
* **Live Mode:** Instantly forwards new messages as they arrive.
* **Zero-Download Forwarding:** Uses Telegram's API to copy media directly between channels without using your server's bandwidth.
* **Flood Wait Handling:** Automatically sleeps and retries when Telegram rate limits are hit.
* **Resumable:** Saves progress to a file (`backup_status.txt`) so you can stop and restart without duplicates.

## 🛠️ Prerequisites

* Python 3.8 or higher
* A Telegram Account (Phone Number)
* API ID and Hash from [my.telegram.org](https://my.telegram.org)

## 📥 Installation

1.  **Clone the repository:**
    ```bash
    git clone [https://github.com/Aryanwadhonkar/ChannelForwarderTelegram.git](https://github.com/Aryanwadhonkar/ChannelForwarderTelegram.git)
    cd ChannelForwarderTelegram
    ```

2.  **Install dependencies:**
    ```bash
    pip install -r requirements.txt
    ```

3.  **Configuration:**
    Open `bot.py` and edit the configuration section:
    ```python
    API_ID = 1234567
    API_HASH = "your_api_hash"
    
    DB_CHANNEL = "-100xxxxxxxxx"      # Source Channel ID
    FORWARD_CHANNELS = [
        "-100xxxxxxxxx",              # Destination Channel ID
    ]
    ```

## ▶️ Usage

Run the script:
```bash
python bot.py
