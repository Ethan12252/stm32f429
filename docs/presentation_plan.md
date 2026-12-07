# 嵌入式系統設計 口頭報告規劃（精簡定案版）

- **課程**：Embedded Computing System Design（Oral Presentation，佔總成績 25%）
- **報告時間**：約 20 分鐘（講解約 15 分鐘 + Live Demo 約 4 分鐘 + Q&A 緩衝）
- **硬體平台**：STM32F429 Discovery（`STM32F429I-DISC1`，僅需 1 條 Mini-USB 線，**免外接杜邦線**）
- **題目**：嵌入式顯示子系統實務 — 以 STM32F429 SPI5 驅動 ILI9341 LCD 與 DMA 效能分析

---

## 1. 報告核心主軸

> **「如何用最省腳位的 SPI 介面驅動一塊 240×320 彩色 LCD，並透過實測說明為什麼大量像素傳輸需要 DMA（Polling vs. DMA）。」**

對應課程章節：
- **Ch3-1**：I/O 介面設計（Polling vs. Interrupt / DMA）
- **Ch4-1**：Computing Platform 匯流排與 DMA 架構
- **Ch5**：程式效能實測與比較

---

## 2. 系統架構方框圖（可直接放入簡報）

```mermaid
flowchart LR
    subgraph MCU["STM32F429ZIT6 (Cortex-M4F, 180 MHz)"]
        CPU["CPU Core<br/>初始化 / 邏輯 / LED 控制"]
        MEM["SRAM / Flash<br/>像素緩衝區 (RGB565)"]
        DMA["DMA2 控制器<br/>自動搬運資料至 SPI"]
        SPI["SPI5 介面<br/>(PF7 SCK, PF9 MOSI)"]
        GPIO["GPIO 控制<br/>PC2 CSX / PD13 DCX"]
        IO["PA0 按鍵 / PG13 LED"]
    end

    subgraph LCD["板載 2.4 吋 LCD (ILI9341)"]
        CTRL["指令解碼與時序控制"]
        GRAM["內建 GRAM<br/>(240 × 320 × 16-bit)"]
        PANEL["TFT-LCD 面板"]
    end

    CPU -->|"設定參數 / 啟動"| DMA
    CPU -->|"Polling 直接送或控制"| SPI
    CPU -->|"切換指令/資料與片選"| GPIO
    MEM -->|"DMA 搬運"| DMA
    DMA -->|"TX 資料流"| SPI
    SPI -->|"SCK / MOSI"| CTRL
    GPIO -->|"CSX / DCX"| CTRL
    CTRL -->|"寫入像素"| GRAM
    GRAM -->|"自動掃描顯示"| PANEL
```

---

## 3. 硬體腳位對應（已核對 UM1670 Rev 6 Table 7）

| STM32F429 腳位 | 開發板功能 | 角色說明 |
| :--- | :--- | :--- |
| `PF7` | `SPI5_SCK` | SPI 時脈線 |
| `PF9` | `SPI5_MOSI` | SPI 資料輸出線 |
| `PC2` | `CSX` | LCD 片選腳（Low 有效） |
| `PD13` | `DCX` (`WRX`) | 指令 / 資料切換腳（Low = 指令，High = 像素資料） |
| `PD12` | `RDX` | 讀取腳位（純寫入時維持 High） |
| `PA0` | User Button (`B1`) | Demo 切換 Polling / DMA 模式 |
| `PG13` / `PG14` | User LED (`LD3` / `LD4`) | 觀察刷屏期間 CPU 是否卡頓 |
| `PA9` / `PA10` | `USART1` (ST-LINK VCP) | 選用，透過 USB 印出耗時數據到電腦 |

---

## 4. 投影片大綱（共 11 頁，節奏從容）

1. **Slide 1 — 封面**
   - 題目、報告人、硬體平台（STM32F429 Discovery，免接線）
2. **Slide 2 — 動機與系統架構方框圖（2 分鐘）**
   - 為什麼需要顯示子系統？為什麼選「純 SPI」而不是佔滿腳位的「LTDC 並口」？
   - 放上第 2 節的系統架構方框圖，先讓大家看懂整體資料流。
3. **Slide 3 — SPI 介面簡介（2 分鐘）**
   - 什麼是 SPI：Master-Slave 同步串列通訊（`SCK`、`MOSI`、`MISO`、`CS`）。
   - 本板重點：靠額外的 `DCX` 腳位切換「下指令」與「傳像素」。
4. **Slide 4 — ILI9341 LCD 簡介（2 分鐘）**
   - ILI9341 是什麼：內建 **GRAM（顯示記憶體）** 的 240×320 TFT 驅動 IC，不需 MCU 外掛 SDRAM 就能維持畫面。
   - 色彩格式：RGB565（每像素 2 bytes），滿屏一次需傳送 $240 \times 320 \times 2 = 153,600\text{ bytes}$。
5. **Slide 5 — ILI9341 核心控制流程（1.5 分鐘）**
   - 開機初始化（設成 RGB565、開啟顯示，細部暫存器略過）。
   - 畫圖三步驟：`0x2A`（設 X 座標範圍）→ `0x2B`（設 Y 座標範圍）→ `0x2C`（連續送像素資料）。
6. **Slide 6 — 問題點：CPU Polling 傳輸瓶頸（2 分鐘）**
   - 用 `HAL_SPI_Transmit()` 送 153.6 KB 時，CPU 必須全程等待每個 byte 送完。
   - 結果：刷屏期間 CPU 100% 被佔用，LED 閃爍或按鍵偵測會卡住。
7. **Slide 7 — DMA 簡介與運作架構（2.5 分鐘）**
   - 什麼是 DMA（Direct Memory Access）：不經過 CPU，直接由硬體控制器把資料從記憶體搬到週邊（`SRAM → DMA2 → SPI5`）。
   - 搭配 `HAL_SPI_Transmit_DMA()`：CPU 下完命令就能去做別的事，搬完由中斷通知。
8. **Slide 8 — Polling vs. DMA 實測數據對比（2 分鐘）**
   - 實作完成後填入實際量測數字：SPI 時脈、單幀刷新時間（ms）、刷屏期間 CPU 空閒比例 / LED 閃爍反應。
9. **Slide 9 — 架構總結與取捨（1 分鐘）**
   - 一張簡表對比：**純 SPI**（腳位少、實作簡單、適合狀態顯示）vs. **LTDC 並口**（高幀率、需消耗大量腳位與 SDRAM）。
   - 呼應課程 Ch3/Ch4 核心觀念。
10. **Slide 10 — Demo 說明與接線環境（0.5 分鐘）**
    - 說明按鍵 `PA0` 操作方式與觀察重點（螢幕變化 + `PG13` LED 反應）。
11. **Slide 11 — Live Demo（3.5–4 分鐘）**
    - 實機展示純 SPI 點亮螢幕與切換畫面。
    - 現場按按鈕切換 **Polling 刷屏** vs. **DMA 刷屏**，讓台下直接看到 LED 頓住 vs. 流暢閃爍的差別，並印出耗時。

---

## 5. 下一步實作清單

- [ ] **Step 1**：建立 STM32CubeMX 專案（啟用 `SPI5` + TX DMA、`PC2`/`PD13`/`PD12`、`PA0`/`PG13`/`PG14`、`USART1` VCP）。
- [ ] **Step 2**：寫入 ILI9341 精簡版驅動（Initialization + `SetWindow` + `FillScreen`），用 Polling 先成功點亮螢幕。
- [ ] **Step 3**：加上 `HAL_SPI_Transmit_DMA` 與按鈕切換，量測 Polling vs. DMA 耗時並觀察 LED 並行表現。
- [ ] **Step 4**：把實測數據填回 Slide 8，製作投影片並預演。
