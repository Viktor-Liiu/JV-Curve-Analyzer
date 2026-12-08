"""Desktop measurement labels and display-only translations of analysis messages."""

from __future__ import annotations

import re
from functools import lru_cache

from jv_curve_analyzer.i18n import current_language, tr

MESSAGES: dict[str, tuple[str, str, str, str]] = {
    "No analysis record selected.": (
        "未选择分析记录。",
        "尚未選取分析記錄。",
        "Запись анализа не выбрана.",
        "解析結果が選択されていません。",
    ),
    "Unavailable": ("不可用", "無法使用", "Недоступно", "利用不可"),
    "No QC issues reported.": (
        "未发现质量问题。",
        "未發現品質問題。",
        "Проблем качества не выявлено.",
        "品質上の問題は報告されていません。",
    ),
    "Analysis unavailable for this file.": (
        "此文件无法分析。",
        "無法分析此檔案。",
        "Анализ этого файла недоступен.",
        "このファイルは解析できません。",
    ),
    "Analysis detail categories": (
        "分析详情分类",
        "分析詳細資料類別",
        "Разделы анализа",
        "解析情報の分類",
    ),
    "Metrics": ("参数", "參數", "Параметры", "特性値"),
    "Measurement": ("测量信息", "量測資訊", "Измерение", "測定情報"),
    "Warnings": ("警告", "警告", "Предупреждения", "警告"),
    "Photovoltaic metrics": (
        "光伏参数",
        "光伏參數",
        "Фотоэлектрические параметры",
        "太陽電池の特性値",
    ),
    "Analysis status:": ("分析状态：", "分析狀態：", "Статус анализа:", "解析状態："),
    "Pixel area:": ("像素面积：", "像素面積：", "Площадь пикселя:", "ピクセル面積："),
    "Processed points:": ("处理后点数：", "處理後點數：", "Обработано точек:", "処理後の点数："),
    "Semantic scan direction:": (
        "扫描方向：",
        "掃描方向：",
        "Направление сканирования:",
        "掃引方向：",
    ),
    "Acquisition order:": ("采集顺序：", "擷取順序：", "Порядок сбора данных:", "取得順序："),
    "Quality control": ("质量控制", "品質管制", "Контроль качества", "品質管理"),
    "QC status:": ("质控状态：", "品管狀態：", "Статус качества:", "品質判定："),
    "Score:": ("评分：", "評分：", "Оценка:", "スコア："),
    "QC issues:": ("质控问题：", "品管問題：", "Замечания по качеству:", "品質上の問題："),
    "Analysis warnings and errors:": (
        "分析警告与错误：",
        "分析警告與錯誤：",
        "Предупреждения и ошибки анализа:",
        "解析の警告とエラー：",
    ),
    "Warning — {message}": (
        "警告 — {message}",
        "警告 — {message}",
        "Предупреждение — {message}",
        "警告 — {message}",
    ),
    "Error — {message}": (
        "错误 — {message}",
        "錯誤 — {message}",
        "Ошибка — {message}",
        "エラー — {message}",
    ),
    "No analysis warnings or errors.": (
        "分析未发现警告或错误。",
        "分析未發現警告或錯誤。",
        "Нет предупреждений и ошибок анализа.",
        "解析の警告やエラーはありません。",
    ),
    "Valid": ("有效", "有效", "Корректно", "有効"),
    "Warning": ("警告", "警告", "Предупреждение", "警告"),
    "Invalid": ("无效", "無效", "Некорректно", "無効"),
    "Valid With Warnings": (
        "有效，有警告",
        "有效，有警告",
        "Корректно с предупреждениями",
        "有効（警告あり）",
    ),
    "Needs Review": ("需复核", "需複核", "Требуется проверка", "要確認"),
    "Reverse": ("反向", "反向", "Обратное", "逆方向"),
    "Forward": ("正向", "正向", "Прямое", "順方向"),
    "INCREASING": ("递增", "遞增", "По возрастанию", "昇順"),
    "DECREASING": ("递减", "遞減", "По убыванию", "降順"),
    "REPEATED_OR_UNKNOWN": (
        "重复或未知",
        "重複或未知",
        "Повторы или неизвестный порядок",
        "重複または不明",
    ),
    "VOLTAGE_RESET": ("电压重置", "電壓重設", "Сброс напряжения", "電圧リセット"),
    "NONMONOTONIC": ("非单调", "非單調", "Немонотонный", "非単調"),
    "UNKNOWN": ("未知", "未知", "Неизвестно", "不明"),
    "Details": ("详情", "詳細資料", "Подробности", "詳細"),
    "Show or hide analysis details": (
        "显示或隐藏分析详情",
        "顯示或隱藏分析詳細資料",
        "Показать или скрыть сведения об анализе",
        "解析の詳細を表示または非表示",
    ),
    "Collapse the analysis details panel": (
        "收起分析详情面板",
        "收合分析詳細資料面板",
        "Свернуть панель анализа",
        "解析の詳細パネルを折りたたむ",
    ),
    "Expand the analysis details panel": (
        "展开分析详情面板",
        "展開分析詳細資料面板",
        "Развернуть панель анализа",
        "解析の詳細パネルを展開",
    ),
    "Compact layout": ("紧凑布局", "精簡配置", "Компактный вид", "コンパクト表示"),
    "Very compact layout": ("极简布局", "極簡配置", "Сжатый вид", "最小表示"),
    "Select one or more analyzed files to preview.": (
        "请选择一个或多个已分析的文件进行预览。",
        "請選取一或多個已分析的檔案以預覽。",
        "Для просмотра выберите один или несколько проанализированных файлов.",
        "解析済みのファイルを 1 つ以上選択するとプレビューできます。",
    ),
    "Plot axis limits": ("坐标轴范围", "座標軸範圍", "Диапазоны осей", "軸の範囲"),
    "X minimum in volts": (
        "X 轴最小值（V）",
        "X 軸最小值（V）",
        "Минимум X, В",
        "X 軸の最小値（V）",
    ),
    "X maximum in volts": (
        "X 轴最大值（V）",
        "X 軸最大值（V）",
        "Максимум X, В",
        "X 軸の最大値（V）",
    ),
    "Y minimum in milliamperes per square centimetre": (
        "Y 轴最小值（mA/cm²）",
        "Y 軸最小值（mA/cm²）",
        "Минимум Y, мА/см²",
        "Y 軸の最小値（mA/cm²）",
    ),
    "Y maximum in milliamperes per square centimetre": (
        "Y 轴最大值（mA/cm²）",
        "Y 軸最大值（mA/cm²）",
        "Максимум Y, мА/см²",
        "Y 軸の最大値（mA/cm²）",
    ),
    "Apply Limits": ("应用范围", "套用範圍", "Применить", "範囲を適用"),
    "Apply manual axis limits": (
        "应用手动设置的坐标轴范围",
        "套用手動設定的座標軸範圍",
        "Применить заданные вручную диапазоны осей",
        "手動指定した軸の範囲を適用",
    ),
    "Auto Limits": ("自动范围", "自動範圍", "Авто", "自動設定"),
    "Restore automatic axis limits": (
        "恢复自动坐标轴范围",
        "還原自動座標軸範圍",
        "Вернуть автоматический выбор диапазонов осей",
        "軸の範囲を自動設定に戻す",
    ),
    "Axis limits status": (
        "坐标轴范围状态",
        "座標軸範圍狀態",
        "Режим диапазонов осей",
        "軸範囲の設定状態",
    ),
    "X min": ("X 最小", "X 最小", "X мин.", "X 最小"),
    "X max": ("X 最大", "X 最大", "X макс.", "X 最大"),
    "Y min": ("Y 最小", "Y 最小", "Y мин.", "Y 最小"),
    "Y max": ("Y 最大", "Y 最大", "Y макс.", "Y 最大"),
    "Automatic limits are active.": (
        "已启用自动范围。",
        "已啟用自動範圍。",
        "Автоматические диапазоны.",
        "自動範囲を使用中です。",
    ),
    "Manual limits are active.": (
        "已启用手动范围。",
        "已啟用手動範圍。",
        "Диапазоны заданы вручную.",
        "手動範囲を使用中です。",
    ),
    "{message}  Units: X in V; Y in mA cm⁻²": (
        "{message}  单位：X 为 V，Y 为 mA cm⁻²",
        "{message}  單位：X 為 V，Y 為 mA cm⁻²",
        "{message}  X — В, Y — мА/см²",
        "{message}  単位：X は V、Y は mA cm⁻²",
    ),
    "Axis limits must be finite numbers.": (
        "坐标轴范围必须是有限数值。",
        "座標軸範圍必須是有限數值。",
        "Задайте конечные границы осей.",
        "軸の範囲に有限の数値を指定してください。",
    ),
    "X minimum must be smaller than X maximum.": (
        "X 最小值必须小于最大值。",
        "X 最小值必須小於最大值。",
        "Минимум X должен быть меньше максимума.",
        "X の最小値は最大値より小さくしてください。",
    ),
    "Y minimum must be smaller than Y maximum.": (
        "Y 最小值必须小于最大值。",
        "Y 最小值必須小於最大值。",
        "Минимум Y должен быть меньше максимума.",
        "Y の最小値は最大値より小さくしてください。",
    ),
    "Plot display and export controls": (
        "绘图显示与导出控件",
        "繪圖顯示與匯出控制項",
        "Параметры отображения и экспорта графика",
        "グラフの表示と出力の設定",
    ),
    "Show Voc marker": (
        "显示 Voc 标记",
        "顯示 Voc 標記",
        "Показать отметку Voc",
        "Voc マーカーを表示",
    ),
    "Show Jsc marker": (
        "显示 Jsc 标记",
        "顯示 Jsc 標記",
        "Показать отметку Jsc",
        "Jsc マーカーを表示",
    ),
    "Show Pmax area": (
        "显示 Pmax 区域",
        "顯示 Pmax 區域",
        "Показать область Pmax",
        "Pmax の領域を表示",
    ),
    "Legend": ("图例", "圖例", "Легенда", "凡例"),
    "Grid": ("网格", "格線", "Сетка", "グリッド"),
    "Show": ("显示", "顯示", "Показать", "表示"),
    "Show metrics": ("显示参数", "顯示參數", "Показать параметры", "特性値を表示"),
    "Transparent background": ("透明背景", "透明背景", "Прозрачный фон", "背景を透明にする"),
    "Copy PNG": ("复制 PNG", "複製 PNG", "Копия PNG", "PNG をコピー"),
    "Save PNG": ("保存 PNG", "儲存 PNG", "Сохранить PNG", "PNG を保存"),
    "Copy SVG": ("复制 SVG", "複製 SVG", "Копия SVG", "SVG をコピー"),
    "Save SVG": ("保存 SVG", "儲存 SVG", "Сохранить SVG", "SVG を保存"),
    "vector": ("矢量", "向量", "векторный формат", "ベクター"),
    (
        "{action} at the current plot size ({quality}). Resize the "
        "preview to change the output. The side table is excluded."
    ): (
        "按当前图表大小{action}（{quality}）。可调整预览大小来改变输出尺寸。输出不含侧栏表格。",
        "依目前圖表大小{action}（{quality}）。調整預覽大小即可變更輸出尺寸。輸出不含側邊表格。",
        "{action} в текущем размере графика ({quality}). Меняйте размер области "
        "просмотра для настройки размера вывода. Боковая таблица не включается.",
        "現在のグラフサイズで{action}（{quality}）。出力サイズはプレビューの大きさで調整できます。横の表は含まれません。",
    ),
    "Items": ("标记", "標記", "Метки", "マーカー"),
    "Areas": ("区域", "區域", "Области", "領域"),
    "View": ("视图", "檢視", "Вид", "表示"),
    "Plot": ("绘图", "繪圖", "График", "グラフ"),
    "Export": ("导出", "匯出", "Экспорт", "エクスポート"),
    "Limits": ("范围", "範圍", "Границы", "軸範囲"),
    "Summary": ("汇总", "摘要", "Сводка", "概要"),
    "Selected Curves": ("已选曲线", "已選曲線", "Выбранные кривые", "選択した曲線"),
    "Overlay summary": ("叠加曲线汇总", "疊圖摘要", "Сводка по наложению", "重ね描きの概要"),
    "Selected records": ("已选记录", "已選記錄", "Выбрано записей", "選択したデータ"),
    "Valid curves": ("有效曲线", "有效曲線", "Корректные кривые", "有効な曲線"),
    "Warning curves": ("有警告的曲线", "有警告的曲線", "С предупреждениями", "警告のある曲線"),
    "Invalid curves": ("无效曲线", "無效曲線", "Некорректные кривые", "無効な曲線"),
    "Previewed curves": ("预览曲线", "預覽曲線", "В предпросмотре", "プレビュー中の曲線"),
    "Best PCE": ("最高 PCE", "最高 PCE", "Лучшая PCE", "最高 PCE"),
    "Mean PCE": ("平均 PCE", "平均 PCE", "Средняя PCE", "平均 PCE"),
    "Median PCE": ("PCE 中位数", "PCE 中位數", "Медиана PCE", "PCE の中央値"),
    "Minimum PCE": ("最低 PCE", "最低 PCE", "Минимум PCE", "最低 PCE"),
    "PCE range": ("PCE 极差", "PCE 全距", "Размах PCE", "PCE の範囲"),
    "Previewing {preview} of {selected} selected curves.": (
        "已选 {selected} 条曲线，正在预览其中 {preview} 条。",
        "已選取 {selected} 條曲線，正在預覽其中 {preview} 條。",
        "Предпросмотр {preview} из {selected} выбранных кривых.",
        "選択した {selected} 本のうち {preview} 本をプレビュー中です。",
    ),
    "Toggle overlay curve legend": (
        "切换叠加曲线图例",
        "切換疊圖圖例",
        "Переключить легенду кривых",
        "重ね描きの凡例を切り替える",
    ),
    "Show or hide the scrollable overlay curve legend": (
        "显示或隐藏可滚动的叠加曲线图例",
        "顯示或隱藏可捲動的疊圖圖例",
        "Показать или скрыть прокручиваемую легенду кривых",
        "スクロール可能な重ね描きの凡例を表示または非表示",
    ),
    "No valid or warning curves are available to plot.": (
        "没有可绘制的有效曲线或带警告的曲线。",
        "沒有可繪製的有效曲線或帶警告的曲線。",
        "Нет доступных для построения корректных кривых или кривых с предупреждениями.",
        "描画できる有効な曲線または警告付きの曲線がありません。",
    ),
    "Select two or more analyzed files to compare.": (
        "请选择至少两个已分析的文件进行比较。",
        "請選取至少兩個已分析的檔案進行比較。",
        "Для сравнения выберите не менее двух проанализированных файлов.",
        "比較する解析済みファイルを 2 つ以上選択してください。",
    ),
    "Overlay curve legend": ("叠加曲线图例", "疊圖圖例", "Легенда кривых", "重ね描きの凡例"),
    "Hide legend": ("隐藏图例", "隱藏圖例", "Скрыть легенду", "凡例を隠す"),
    "The curve legend is expanded. Activate to collapse it.": (
        "图例已展开，点击可收起。",
        "圖例已展開，點選即可收合。",
        "Легенда развёрнута. Нажмите, чтобы свернуть.",
        "凡例が表示されています。クリックすると閉じます。",
    ),
    "Show legend ({count})": (
        "显示图例（{count}）",
        "顯示圖例（{count}）",
        "Показать легенду ({count})",
        "凡例を表示（{count}）",
    ),
    "The curve legend is collapsed. Activate to expand it.": (
        "图例已收起，点击可展开。",
        "圖例已收合，點選即可展開。",
        "Легенда свёрнута. Нажмите, чтобы развернуть.",
        "凡例が閉じています。クリックすると表示します。",
    ),
    " (simplified)": ("（简化）", "（簡化）", " (упрощённо)", "（簡易）"),
    "{count} curves{mode}: {valid} valid, {warning} warning": (
        "{count} 条曲线{mode}：有效 {valid}，警告 {warning}",
        "{count} 條曲線{mode}：有效 {valid}，警告 {warning}",
        "Кривых{mode} — {count}, корректных — {valid}, с предупреждениями — {warning}",
        "曲線 {count} 本{mode}、有効 {valid} 本、警告 {warning} 本",
    ),
    "; preview {preview}/{selected}": (
        "，预览 {preview}/{selected}",
        "，預覽 {preview}/{selected}",
        ", предпросмотр {preview}/{selected}",
        "、プレビュー {preview}/{selected}",
    ),
    "; {count} invalid excluded": (
        "，已排除 {count} 条无效曲线",
        "，已排除 {count} 條無效曲線",
        ", исключено некорректных — {count}",
        "、無効な {count} 本を除外",
    ),
    "Simplified overlay": ("简化叠加图", "簡化疊圖", "Упрощённое наложение", "簡易重ね描き"),
    "Overlay": ("叠加图", "疊圖", "Наложение", "重ね描き"),
    "{mode}: {count} curve(s) shown ({valid} valid, {warning} warning)": (
        "{mode}：显示 {count} 条曲线（有效 {valid}，警告 {warning}）",
        "{mode}：顯示 {count} 條曲線（有效 {valid}，警告 {warning}）",
        "{mode}. Показано кривых — {count} (корректных — {valid}, с предупреждениями — {warning})",
        "{mode}：曲線 {count} 本を表示（有効 {valid} 本、警告 {warning} 本）",
    ),
    " from a {preview}-of-{selected} confirmed preview": (
        "，已确认预览 {selected} 条中的 {preview} 条",
        "，已確認預覽 {selected} 條中的 {preview} 條",
        " из подтверждённого набора {preview} из {selected}",
        "、確認済みプレビューは {selected} 本中 {preview} 本",
    ),
    "; {count} invalid/unplottable excluded": (
        "，已排除 {count} 条无效或无法绘制的曲线",
        "，已排除 {count} 條無效或無法繪製的曲線",
        ", исключено некорректных или недоступных для построения — {count}",
        "、無効または描画できない {count} 本を除外",
    ),
    "{status}.": ("{status}。", "{status}。", "{status}.", "{status}。"),
    "The selected analysis record is not plottable.": (
        "无法绘制所选分析记录。",
        "無法繪製所選分析記錄。",
        "Выбранную запись анализа нельзя отобразить на графике.",
        "選択した解析結果は描画できません。",
    ),
    "Select one analyzed file to preview.": (
        "请选择一个已分析的文件进行预览。",
        "請選取一個已分析的檔案以預覽。",
        "Для просмотра выберите один проанализированный файл.",
        "プレビューする解析済みファイルを 1 つ選択してください。",
    ),
    "Preview unavailable": (
        "无法预览",
        "無法預覽",
        "Предпросмотр недоступен",
        "プレビューできません",
    ),
    "The selected analysis record has no processed curve.": (
        "所选分析记录没有处理后的曲线。",
        "所選分析記錄沒有處理後的曲線。",
        "В выбранной записи нет обработанной кривой.",
        "選択した解析結果に処理済みの曲線がありません。",
    ),
    "Quick Access": ("快速访问", "快速存取", "Быстрый доступ", "クイックアクセス"),
    "Pin to Quick Access": (
        "固定到快速访问",
        "釘選到快速存取",
        "Закрепить в быстром доступе",
        "クイックアクセスにピン留め",
    ),
    "Open": ("打开", "開啟", "Открыть", "開く"),
    "Show in Folder Tree": (
        "在文件夹树中显示",
        "在資料夾樹狀目錄中顯示",
        "Показать в дереве папок",
        "フォルダーツリーに表示",
    ),
    "Remove": ("移除", "移除", "Удалить", "削除"),
    "Home": ("主目录", "家目錄", "Домашняя папка", "ホーム"),
    "Desktop": ("桌面", "桌面", "Рабочий стол", "デスクトップ"),
    "Documents": ("文档", "文件", "Документы", "ドキュメント"),
    "Downloads": ("下载", "下載", "Загрузки", "ダウンロード"),
    "Unavailable - the location is retained": (
        "位置不可用，已保留此位置",
        "位置無法使用，已保留此位置",
        "Расположение недоступно, но сохранено",
        "現在アクセスできません。場所は保持されています",
    ),
    "Availability will be checked when opened": (
        "打开时将检查此位置是否可用",
        "開啟時將檢查此位置是否可用",
        "Доступность проверяется при открытии",
        "開くときにアクセスできるか確認します",
    ),
    "File name": ("文件名", "檔案名稱", "Имя файла", "ファイル名"),
    "File": ("文件", "檔案", "Файл", "ファイル"),
    "Curve": ("曲线", "曲線", "Кривая", "曲線"),
    "Curve color: {color}": (
        "曲线颜色：{color}",
        "曲線顏色：{color}",
        "Цвет кривой: {color}",
        "曲線の色：{color}",
    ),
    "Errors:": ("错误：", "錯誤：", "Ошибки:", "エラー："),
    "Warnings:": ("警告：", "警告：", "Предупреждения:", "警告："),
    "Area must be positive": (
        "面积必须大于零",
        "面積必須大於零",
        "Площадь должна быть положительной",
        "面積には正の値が必要です",
    ),
    "Too few numeric points for a reliable curve": (
        "有效数值点过少，曲线可靠性不足",
        "有效數值點過少，曲線可靠性不足",
        "Недостаточно числовых точек для надёжной кривой",
        "数値データが少なすぎるため、曲線の信頼性が不足しています",
    ),
    "Rows with non-finite voltage or current were ignored": (
        "已忽略电压或电流为非有限数值的行",
        "已略過電壓或電流為非有限數值的列",
        "Строки с неконечными значениями напряжения или тока пропущены",
        "電圧または電流が有限値でない行を除外しました",
    ),
    "Duplicate voltage values are present": (
        "存在重复的电压值",
        "存在重複的電壓值",
        "Есть повторяющиеся значения напряжения",
        "電圧の値に重複があります",
    ),
    "Repeated identical rows are present": (
        "存在完全相同的重复行",
        "存在完全相同的重複列",
        "Есть полностью совпадающие строки",
        "まったく同じ行が重複しています",
    ),
    "A large voltage reset occurs in acquisition order": (
        "按采集顺序观察，电压出现大幅回跳",
        "依擷取順序觀察，電壓出現大幅回跳",
        "В последовательности измерений обнаружен резкий сброс напряжения",
        "取得順に見ると電圧が大きくリセットされています",
    ),
    "The acquired points contain multiple voltage scan segments": (
        "采集点包含多个电压扫描段",
        "擷取的資料點包含多個電壓掃描區段",
        "Данные содержат несколько участков сканирования напряжения",
        "取得データに複数の電圧掃引区間があります",
    ),
    "Source voltage order changes direction": (
        "原始电压序列发生方向变化",
        "原始電壓序列發生方向變化",
        "В исходных данных меняется направление изменения напряжения",
        "元の電圧データで掃引方向が変化しています",
    ),
    "Voltage range does not include zero": (
        "电压范围不包含零点",
        "電壓範圍不包含零點",
        "Диапазон напряжений не включает ноль",
        "電圧範囲に 0 V が含まれていません",
    ),
    "Voltage range extends outside the selected policy warning range": (
        "电压范围超出当前质控规则的警告范围",
        "電壓範圍超出目前品管規則的警告範圍",
        "Диапазон напряжений выходит за пределы предупреждения выбранного правила",
        "電圧範囲が選択した品質基準の警告範囲を超えています",
    ),
    "Jsc could not be interpolated at V=0": (
        "无法在 V=0 处插值得到 Jsc",
        "無法在 V=0 處內插得出 Jsc",
        "Не удалось интерполировать Jsc при V=0",
        "V=0 で Jsc を補間できません",
    ),
    "No usable current zero crossing was found": (
        "未找到可用的电流过零点",
        "找不到可用的電流過零點",
        "Не найден пригодный переход тока через ноль",
        "使用可能な電流のゼロ交差点がありません",
    ),
    "Multiple current zero crossings are present": (
        "存在多个电流过零点",
        "存在多個電流過零點",
        "Ток несколько раз пересекает ноль",
        "電流のゼロ交差点が複数あります",
    ),
    "Too few points lie in the generating quadrant": (
        "发电象限内的数据点过少",
        "發電象限內的資料點過少",
        "Недостаточно точек в квадранте генерации",
        "発電象限内のデータ点が不足しています",
    ),
    "MPP is unavailable": (
        "无法计算最大功率点（MPP）",
        "無法計算最大功率點（MPP）",
        "Точка максимальной мощности (MPP) недоступна",
        "最大出力点（MPP）を算出できません",
    ),
    "MPP occurs at a generating-range boundary": (
        "最大功率点（MPP）位于发电区间边界",
        "最大功率點（MPP）位於發電區間邊界",
        "MPP находится на границе диапазона генерации",
        "最大出力点（MPP）が発電領域の境界にあります",
    ),
    "FF is unavailable": ("无法计算 FF", "無法計算 FF", "FF недоступен", "FF を算出できません"),
    "FF is non-finite": (
        "FF 不是有限数值",
        "FF 不是有限數值",
        "Значение FF не является конечным",
        "FF が有限値ではありません",
    ),
    "FF is outside 0 to 1": (
        "FF 超出 0 到 1 的范围",
        "FF 超出 0 到 1 的範圍",
        "FF вне диапазона от 0 до 1",
        "FF が 0～1 の範囲外です",
    ),
    "PCE is unavailable": (
        "无法计算 PCE",
        "無法計算 PCE",
        "PCE недоступна",
        "PCE を算出できません",
    ),
    "PCE is negative": ("PCE 为负值", "PCE 為負值", "PCE отрицательна", "PCE が負の値です"),
    "PCE exceeds the selected policy warning range": (
        "PCE 超出当前质控规则的警告范围",
        "PCE 超出目前品管規則的警告範圍",
        "PCE превышает порог предупреждения выбранного правила",
        "PCE が選択した品質基準の警告範囲を超えています",
    ),
    "Voc is outside the selected policy warning range": (
        "Voc 超出当前质控规则的警告范围",
        "Voc 超出目前品管規則的警告範圍",
        "Voc выходит за пределы предупреждения выбранного правила",
        "Voc が選択した品質基準の警告範囲外です",
    ),
    "Absolute Jsc exceeds the broad review threshold": (
        "Jsc 的绝对值超过复核阈值",
        "Jsc 的絕對值超過複核門檻",
        "Модуль Jsc превышает порог проверки",
        "Jsc の絶対値が確認しきい値を超えています",
    ),
    "A sustained steep region is locally continuous rather than an isolated spike": (
        "持续陡变区在局部连续，未判为孤立尖峰",
        "持續陡變區在局部連續，未判為孤立尖峰",
        "Участок с большим наклоном локально непрерывен, одиночного выброса нет",
        "急勾配が続く領域は局所的に連続しており、孤立したスパイクではありません",
    ),
    "A current transient is limited to guarded acquisition endpoint points": (
        "电流瞬变仅出现在采集端点保护区内",
        "電流瞬變僅出現在擷取端點保護區內",
        "Переходный процесс тока ограничен защитной зоной у концов записи",
        "電流の過渡変化は取得データの端点保護区間内に限られます",
    ),
    "An interior current point deviates sharply and immediately recovers": (
        "区间内有一个电流点大幅偏离，随后立即恢复",
        "區間內有一個電流點大幅偏離，隨後立即恢復",
        "Внутри диапазона есть резкое отклонение тока в одной точке с немедленным восстановлением",
        "内部の 1 点で電流が急激に外れ、直後に回復しています",
    ),
    "Multiple interior current discontinuities recover after isolated points": (
        "区间内多处电流在单点突变后恢复",
        "區間內多處電流在單點突變後恢復",
        "Внутри диапазона есть несколько одиночных скачков тока с восстановлением",
        "内部の複数箇所で電流が 1 点だけ急変して回復しています",
    ),
    "V=0 is outside the scanned voltage range; Jsc unavailable": (
        "扫描电压范围不包含 V=0，无法计算 Jsc",
        "掃描電壓範圍不包含 V=0，無法計算 Jsc",
        "V=0 вне диапазона сканирования, Jsc недоступен",
        "V=0 が掃引範囲外のため、Jsc を算出できません",
    ),
    "No J=0 crossing found; Voc unavailable": (
        "未发现 J=0 交点，无法计算 Voc",
        "未找到 J=0 交點，無法計算 Voc",
        "Пересечение J=0 не найдено, Voc недоступно",
        "J=0 との交点がないため、Voc を算出できません",
    ),
    "No generating-quadrant point found for Pmax": (
        "发电象限内没有可计算 Pmax 的数据点",
        "發電象限內沒有可計算 Pmax 的資料點",
        "В квадранте генерации нет точек для расчёта Pmax",
        "発電象限に Pmax の算出に使える点がありません",
    ),
    "FF is outside the expected 0 to 1 range": (
        "FF 超出预期的 0 到 1 范围",
        "FF 超出預期的 0 到 1 範圍",
        "FF вне ожидаемого диапазона от 0 до 1",
        "FF が想定範囲の 0～1 を外れています",
    ),
    "PCE is outside the expected 0 to 40% range": (
        "PCE 超出预期的 0 到 40% 范围",
        "PCE 超出預期的 0 到 40% 範圍",
        "PCE вне ожидаемого диапазона от 0 до 40%",
        "PCE が想定範囲の 0～40% を外れています",
    ),
    "The CSV contains a NUL byte. Check the file encoding or source data.": (
        "CSV 含有 NUL 字节。请检查文件编码或原始数据。",
        "CSV 含有 NUL 位元組。請檢查檔案編碼或原始資料。",
        "В CSV есть байт NUL. Проверьте кодировку или исходные данные.",
        "CSV に NUL バイトが含まれています。文字コードまたは元データを確認してください。",
    ),
    "The CSV file is empty.": (
        "CSV 文件为空。",
        "CSV 檔案是空的。",
        "Файл CSV пуст.",
        "CSV ファイルが空です。",
    ),
    "The CSV file is not valid UTF-8 or UTF-8 with BOM.": (
        "CSV 文件不是有效的 UTF-8 或带 BOM 的 UTF-8 编码。",
        "CSV 檔案不是有效的 UTF-8 或含 BOM 的 UTF-8 編碼。",
        "Требуется CSV в кодировке UTF-8 с BOM или без него.",
        "CSV の文字コードは UTF-8 または BOM 付き UTF-8 にしてください。",
    ),
    "Data rows contain more fields than the CSV header. Check the delimiters.": (
        "数据行的字段数超过 CSV 表头，请检查分隔符。",
        "資料列的欄位數超過 CSV 標頭，請檢查分隔符號。",
        "В строках данных больше полей, чем в заголовке CSV. Проверьте разделители.",
        "データ行の項目数が CSV ヘッダーより多くなっています。区切り文字を確認してください。",
    ),
    "Pixel area must be a finite value greater than zero.": (
        "像素面积必须为大于零的有限数值。",
        "像素面積必須為大於零的有限數值。",
        "Площадь пикселя должна быть конечной и положительной.",
        "ピクセル面積には 0 より大きい有限値を指定してください。",
    ),
    (
        "Current-density conversion produced non-finite values; "
        "check the source magnitudes and pixel area."
    ): (
        "电流密度换算产生了非有限数值，请检查原始数据量级和像素面积。",
        "電流密度換算產生了非有限數值，請檢查原始資料量級和像素面積。",
        "При пересчёте плотности тока получены неконечные значения. "
        "Проверьте порядок исходных величин и площадь пикселя.",
        "電流密度の換算結果に有限でない値があります。元の値の桁数とピクセル面積を確認してください。",
    ),
    "Source file became unavailable during analysis; retry after writing is complete.": (
        "分析期间无法访问源文件，请等待写入完成后重试。",
        "分析期間無法存取來源檔案，請等待寫入完成後重試。",
        "Во время анализа файл стал недоступен. Повторите после завершения записи.",
        "解析中に元ファイルにアクセスできなくなりました。書き込み完了後に再試行してください。",
    ),
    "Source file changed during analysis; retry after writing is complete.": (
        "分析期间源文件发生变化，请等待写入完成后重试。",
        "分析期間來源檔案已變更，請等待寫入完成後重試。",
        "Во время анализа файл изменился. Повторите после завершения записи.",
        "解析中に元ファイルが変更されました。書き込み完了後に再試行してください。",
    ),
    "Missing required column(s): {names}.": (
        "缺少必需列：{names}。",
        "缺少必要欄位：{names}。",
        "Отсутствуют обязательные столбцы: {names}.",
        "必須列がありません：{names}。",
    ),
    "Duplicate required column(s): {names}.": (
        "必需列重复：{names}。",
        "必要欄位重複：{names}。",
        "Обязательные столбцы повторяются: {names}.",
        "必須列が重複しています：{names}。",
    ),
    "File was not found: {path}": (
        "找不到文件：{path}",
        "找不到檔案：{path}",
        "Файл не найден: {path}",
        "ファイルが見つかりません：{path}",
    ),
    "Could not read CSV data: {error}": (
        "无法读取 CSV 数据：{error}",
        "無法讀取 CSV 資料：{error}",
        "Не удалось прочитать CSV: {error}",
        "CSV データを読み込めません：{error}",
    ),
    "Ignored {count} row(s) with non-numeric, NaN, or infinite required values.": (
        "已忽略 {count} 行，必需值为非数字、NaN 或无穷大。",
        "已略過 {count} 列，必要值為非數字、NaN 或無限大。",
        "Пропущено строк с нечисловыми значениями, NaN или "
        "бесконечностью в обязательных полях: {count}.",
        "必須値が数値以外、NaN または無限大の {count} 行を除外しました。",
    ),
    "Too few valid numeric J-V points: found {count}, require at least {minimum}.": (
        "有效 J-V 数据点不足：找到 {count} 个，至少需要 {minimum} 个。",
        "有效 J-V 資料點不足：找到 {count} 個，至少需要 {minimum} 個。",
        "Недостаточно числовых точек J-V. Найдено {count}, требуется не менее {minimum}.",
        "有効な J-V データが不足しています。{count} 点ありますが、最低 {minimum} 点必要です。",
    ),
    (
        "Metric calculation produced non-finite values "
        "({names}); check the source magnitudes and pixel area."
    ): (
        "参数计算产生了非有限数值（{names}），请检查原始数据量级和像素面积。",
        "參數計算產生了非有限數值（{names}），請檢查原始資料量級和像素面積。",
        "При расчёте получены неконечные значения ({names}). "
        "Проверьте порядок исходных величин и площадь пикселя.",
        "特性値の計算結果に有限でない値があります（{names}）。元の値の桁数とピクセル面積を確認してください。",
    ),
}


# The core deliberately emits stable English diagnostics for saved records and CSV.
# Capture their variable parts only when they match a known source template.
_DIAGNOSTICS = (
    "Missing required column(s): {names}.",
    "Duplicate required column(s): {names}.",
    "File was not found: {path}",
    "Could not read CSV data: {error}",
    "Ignored {count} row(s) with non-numeric, NaN, or infinite required values.",
    "Too few valid numeric J-V points: found {count}, require at least {minimum}.",
    "Metric calculation produced non-finite values "
    "({names}); check the source magnitudes and pixel area.",
)


def _diagnostic_pattern(template: str) -> re.Pattern[str]:
    from string import Formatter

    parts: list[str] = []
    for literal, field, _, _ in Formatter().parse(template):
        parts.append(re.escape(literal))
        if field:
            kind = r"\d+" if field in ("count", "minimum") else ".+"
            parts.append(f"(?P<{field}>{kind})")
    return re.compile("".join(parts), re.DOTALL)


_PATTERNS = tuple((_diagnostic_pattern(template), template) for template in _DIAGNOSTICS)


def localized_message(message: str) -> str:
    """Translate known diagnostics. Keep instrument, file and system details intact."""
    if current_language() == "en":
        return message
    if message in MESSAGES:
        return tr(message)
    for pattern, template in _PATTERNS:
        if match := pattern.fullmatch(message):
            return tr(template).format(**match.groupdict())
    return message


def preview_font() -> str | None:
    """Choose a CJK face only for the interactive preview's empty and error states."""
    return _preview_font(current_language())


@lru_cache(maxsize=5)
def _preview_font(language: str) -> str | None:
    preferred = {
        "zh_CN": ("Microsoft YaHei", "Noto Sans SC", "SimSun"),
        "zh_TW": ("Microsoft JhengHei", "Noto Sans TC", "MingLiU"),
        "ja": ("Yu Gothic", "Meiryo", "MS Gothic", "Noto Sans JP"),
    }
    if language not in preferred:
        return None
    from matplotlib.font_manager import fontManager

    available = {face.name for face in fontManager.ttflist}
    for fonts in (preferred[language], *preferred.values()):
        for family in fonts:
            if family in available:
                return family
    return None
