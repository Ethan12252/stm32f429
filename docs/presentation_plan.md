# 嵌入式系統設計 口頭報告規劃（定案版）

- **課程**：Embedded Computing System Design（Oral Presentation，佔總成績 25%）
- **報告時間**：約 20 分鐘（講解約 15 分鐘 + Demo 影片約 3 分鐘 + Q&A 緩衝）
- **硬體平台**：STM32F429 Discovery（`STM32F429I-DISCO`，僅需 1 條 Mini-USB 線，**免外接杜邦線**）
- **軟體架構**：Bare-metal C + ST 官方 CMSIS（`stm32f429xx.h`，與 Keil 暫存器風格一致），`arm-none-eabi-gcc` + CMake/Ninja 建置
- **中文題目**：Polling vs. DMA 實測觀察：以 STM32F429 驅動 ILI9341 LCD 為例
- **英文題目**：Polling vs. DMA in Embedded I/O: A Case Study Driving ILI9341 LCD on STM32F429

---

## 1. 報告核心主軸

> **先用「純 SPI 驅動 240×320 彩色 LCD」建立大量慢速 I/O 傳輸場景（單幀 153.6 KB、約 310 ms），引出 CPU Polling 阻塞問題，再透過導入 DMA2 與實機影片觀察，驗證 DMA 如何在不改變 SPI 頻寬的前提下釋放 CPU 並行能力。**

對應課程章節：
- **Ch3-1**：I/O 介面設計（Polling vs. Interrupt / DMA）
- **Ch4-1**：Computing Platform 匯流排矩陣與 DMA 架構
- **Ch5**：程式執行時間分析與頻寬估算

---

## 2. 硬體腳位對應（已核對 UM1670）

| STM32F429 腳位 | 開發板訊號 | 角色說明 |
| :--- | :--- | :--- |
| `PF7` | `SPI5_SCK` | SPI 時脈線（AF5，4 MHz） |
| `PF9` | `SPI5_MOSI` | SPI 資料輸出線（AF5） |
| `PC2` | `CSX` | LCD 片選腳（Low 有效） |
| `PD13` | `DCX` (`WRX`) | 指令 / 資料切換腳（Low = 指令，High = 像素資料） |
| `PD12` | `RDX` | 讀取腳位（純寫入時維持 High） |
| `PC1` | `NCS_MEMS_SPI` | 板載陀螺儀 L3GD20 片選腳（與 SPI5 共線，維持 High 避免衝突） |
| `PA0` | User Button (`B1`) | 切換 Polling / DMA 模式 |
| `PG13` | User LED (`LD3` 綠) | 主迴圈 50 ms 心跳燈，觀察刷屏期間 CPU 是否被阻塞 |
| `PG14` | User LED (`LD4` 紅) | 模式指示燈（滅 = Polling，亮 = DMA） |

---

## 3. 投影片大綱（共 10 頁）

### 一、背景介紹：怎麼驅動一塊 LCD？（約 4.5 分鐘）
1. **Slide 1 — 封面**
   - 標題與報告人
2. **Slide 2 — 顯示介面背景：並口（LTDC）vs. 串列（SPI）**
   - 驅動 TFT-LCD 的兩種路徑：LTDC 並口（20+ 支腳、常需外掛 SDRAM、60 FPS）vs. 純 SPI（4–5 支腳、靠驅動 IC 內建 GRAM、省腳位但吞吐量低）。
   - 本實作採用純 `SPI5` 驅動板載 240×320 ILI9341。
3. **Slide 3 — 如何跟 LCD 溝通：指令與像素（SPI + `DCX`）**
   - 4-wire SPI 同步串列（`SCK`、`MOSI`、`CSX`）搭配 `DCX` 腳位區分「下指令」與「傳像素」。
   - 畫圖三步驟：`0x2A`（設 X 範圍）→ `0x2B`（設 Y 範圍）→ `0x2C`（連續寫入像素進 GRAM）。
4. **Slide 4 — 資料量與傳輸時間估算（引出問題）**
   - RGB565 每像素 2 bytes，滿屏 $240 \times 320 \times 2 = 153{,}600\text{ bytes} = 1{,}228{,}800\text{ bits}$。
   - 在 4 MHz SPI（16 MHz HSI `/4`）下，單幀傳輸時間約 **307–310 ms**。
   - 拋出核心問題：**「這 310 ms 裡，CPU 在做什麼？」**

### 二、觀念回顧：Polling vs. DMA（約 2.5 分鐘）
5. **Slide 5 — I/O 傳輸機制回顧（對應 Ch3-1 / Ch4-1）**
   - 進實驗前先快速複習 **Polling**（CPU 忙等狀態旗標並逐 byte 搬運）與 **DMA**（CPU 設定位址與長度後，由硬體控制器直接搬運資料並在完成時發中斷通知）的核心差異。
   - 一句帶過為何高頻連續像素傳輸不適合用逐 byte Interrupt（每 2 µs 進一次 ISR 開銷過大）。

### 三、實驗設計與實作細節（約 5 分鐘）
6. **Slide 6 — 實驗設計：STM32F429 實測架構**
   - 展示精簡版 `main()`：主迴圈同時跑「50 ms 綠燈心跳 + `PA0` 按鍵偵測 + 全屏刷新」。
   - 對照 Polling（CPU 困在 `SPI5->SR` 忙等 310 ms）與 DMA（`SRAM → DMA2 Stream 4 Ch 2 → SPI5->DR` 非阻塞背景搬運）。
7. **Slide 7 — 實作中遇到的硬體限制與設計**
   - **`NDTR` 16-bit 上限（65,535 筆）**：153.6 KB 無法一次送完 → 改用 15,360 bytes（32 列）strip buffer 分 10 段，於 `DMA2_Stream4_IRQHandler` 中斷自動串接。
   - **記憶體與設計細節**：CCM RAM 無法給 DMA2 存取（buffer 必須放主 SRAM）；心跳燈放在 `main()` 主迴圈而非 `SysTick` 中斷，才能真實反映主執行緒阻塞。

### 四、實測觀察、Demo 與總結（約 5 分鐘）
8. **Slide 8 — Polling vs. DMA 實測觀察與核心結論（對應 Ch5）**
   - **單幀刷屏時間幾乎相同（~310 ms）**：瓶頸在於 4 MHz SPI 匯流排頻寬，DMA 並非加速 SPI。
   - **真正差異在 CPU 佔用率（~100% → <1%）**：CPU 被釋放出來，主迴圈恢復並行能力（50 ms 心跳燈穩定 10 Hz、按鍵即時反應）。
9. **Slide 9 — 實機錄影 Demo 與觀察重點**
   - 說明板載觀察點：紅燈 `LD4`（滅 = Polling，亮 = DMA）、綠燈 `LD3`（50 ms 心跳）、藍鍵 `PA0`（模式切換）。
   - 播放對比影片，直觀呈現綠燈從卡頓變流暢快閃的差異。
10. **Slide 10 — 總結與系統設計取捨**
    - I/O 機制取捨（Polling vs. Interrupt vs. DMA）與顯示介面取捨（SPI vs. LTDC 並口），收斂回課程核心觀念。

---

## 4. 目前進度與後續待辦

- [x] **Step 1**：建立 CMSIS 專案 [stm32f429_lcd_dma](../stm32f429_lcd_dma/)，完成 `SPI5` Polling 與 `DMA2 Stream 4 Ch 2` 分段中斷驅動 ILI9341。
- [x] **Step 2**：實機燒錄驗證通過，確認 Polling 綠燈卡頓 vs. DMA 綠燈穩定 10 Hz 快閃。
- [x] **Step 3**：整理完整技術底稿 [presentation_notes.md](presentation_notes.md) 並推送至 Gitea。
- [ ] **Step 4**：錄製開發板 Polling vs. DMA 切換對比影片。
- [ ] **Step 5**：製作投影片（含官方 PDF 截圖與精簡架構/時間軸示意圖）並預演。
