# 題本逐題截圖 Skill

從試題 PDF 逐題擷取圖片，並協助核對題幹、公式、圖形與選項。可提供成果報告供逐題比對；數學題本模式預設移除圖片中的題號，保留題號於檔名。

## 安裝

在支援安裝自訂 Skill 的 Codex 對話中，複製並貼上：

```text
請從 https://github.com/SAAA-ntcu/exam-question-crop 安裝 exam-question-crop Skill，並確認安裝成功。
```

安裝後若未立即出現在 Skill 清單，請重新啟動 Codex 或開啟新對話。

## 使用

```text
$exam-question-crop 請從我提供的題本逐題截圖，並對照成果報告檢查內容是否完整。
```

請提供題本 PDF；若需要比對成果報告，也請一併提供報告。執行環境需要 Python、PyMuPDF 和 Pillow。Skill 內附的數學截圖模式適用於文字可擷取、單欄且每題完整位於同頁的題本。跨頁、分欄、掃描檔與題組等不同版面需另行處理並檢查，不能保證直接自動裁切完整。
