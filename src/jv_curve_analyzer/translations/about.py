"""Localized About text. Diagnostic reports retain their English keys and values."""

MESSAGES: dict[str, tuple[str, str, str, str]] = {
    "About {app}": (
        "关于 {app}",
        "關於 {app}",
        "О программе {app}",
        "{app} について",
    ),
    "Batch photovoltaic current-voltage analysis": (
        "光伏器件电流–电压曲线批量分析",
        "光伏元件電流–電壓曲線批次分析",
        "Пакетный анализ вольт-амперных характеристик солнечных элементов",
        "太陽電池の電流電圧特性を一括解析",
    ),
    "Technical details": (
        "技术详情",
        "技術詳細資料",
        "Технические сведения",
        "技術情報",
    ),
    "Designed for fast and reproducible photovoltaic J-V analysis.": (
        "用于快速、可复现的光伏 J-V 分析。",
        "用於快速、可重現的光伏 J-V 分析。",
        "Быстрый и воспроизводимый анализ J-V характеристик солнечных элементов.",
        "太陽電池の J-V 特性を迅速に、再現性よく解析できます。",
    ),
    "Open GitHub Profile": (
        "打开 GitHub 主页",
        "開啟 GitHub 個人檔案",
        "Профиль на GitHub",
        "GitHub プロフィールを開く",
    ),
    "Open {author} on GitHub": (
        "在 GitHub 上查看 {author}",
        "在 GitHub 上查看 {author}",
        "Открыть профиль {author} на GitHub",
        "GitHub で {author} のプロフィールを開く",
    ),
    "Copy System Info": (
        "复制系统信息",
        "複製系統資訊",
        "Копировать сведения",
        "システム情報をコピー",
    ),
    "Close": (
        "关闭",
        "關閉",
        "Закрыть",
        "閉じる",
    ),
    "Could not copy system information. Try again.": (
        "无法复制系统信息，请重试。",
        "無法複製系統資訊，請再試一次。",
        "Не удалось скопировать сведения о системе. Повторите попытку.",
        "システム情報をコピーできませんでした。もう一度お試しください。",
    ),
    "System information copied": (
        "已复制系统信息",
        "已複製系統資訊",
        "Сведения о системе скопированы",
        "システム情報をコピーしました",
    ),
    "Could Not Open GitHub": (
        "无法打开 GitHub",
        "無法開啟 GitHub",
        "Не удалось открыть GitHub",
        "GitHub を開けません",
    ),
    "The GitHub profile could not be opened in the default browser.": (
        "无法在默认浏览器中打开 GitHub 主页。",
        "無法在預設瀏覽器中開啟 GitHub 個人檔案。",
        "Не удалось открыть профиль GitHub в браузере по умолчанию.",
        "既定のブラウザーで GitHub プロフィールを開けませんでした。",
    ),
    "{app} application icon": (
        "{app} 应用图标",
        "{app} 應用程式圖示",
        "Значок приложения {app}",
        "{app} のアプリアイコン",
    ),
    "Version {version}": (
        "版本 {version}",
        "版本 {version}",
        "Версия {version}",
        "バージョン {version}",
    ),
    "Stable Release": (
        "稳定版",
        "穩定版",
        "Стабильный выпуск",
        "安定版",
    ),
    "Offline-first desktop application": (
        "优先离线运行的桌面应用",
        "優先離線執行的桌面應用程式",
        "Приложение для автономной работы",
        "オフライン中心のデスクトップアプリ",
    ),
    "Author": (
        "作者",
        "作者",
        "Автор",
        "作者",
    ),
    "GitHub avatar for {author}": (
        "{author} 的 GitHub 头像",
        "{author} 的 GitHub 大頭照",
        "Аватар {author} на GitHub",
        "{author} の GitHub アバター",
    ),
    "Developed by": (
        "开发者",
        "開發者",
        "Разработчик",
        "開発者",
    ),
    "Open GitHub profile for {username}": (
        "打开 {username} 的 GitHub 主页",
        "開啟 {username} 的 GitHub 個人檔案",
        "Открыть профиль {username} на GitHub",
        "{username} の GitHub プロフィールを開く",
    ),
    "Author avatar source: {source}": (
        "作者头像来源：{source}",
        "作者大頭照來源：{source}",
        "Источник аватара автора — {source}",
        "作者のアバターの取得元：{source}",
    ),
    "packaged local GitHub avatar": (
        "软件内置的 GitHub 头像",
        "軟體內附的 GitHub 大頭照",
        "локальная копия аватара GitHub",
        "アプリに同梱の GitHub アバター",
    ),
    "initials fallback": (
        "姓名首字母占位图",
        "姓名首字母替代圖",
        "инициалы вместо фотографии",
        "イニシャルによる代替表示",
    ),
    "Capability Overview": (
        "功能概览",
        "功能概覽",
        "Возможности",
        "主な機能",
    ),
    "Batch Folder Analysis": (
        "批量分析文件夹",
        "批次分析資料夾",
        "Пакетный анализ папок",
        "フォルダーの一括解析",
    ),
    (
        "Scan folders and optional subfolders, calculate photovoltaic metrics, sort "
        "by performance, and identify invalid or warning records."
    ): (
        "扫描文件夹，可选择包含子文件夹。计算光伏参数，按性能排序，并标出无效或有警告的记录。",
        "掃描資料夾，可選擇包含子資料夾。計算光伏參數、依效能排序，並標示無效或有警告的紀錄。",
        (
            "Сканируйте папки и при необходимости вложенные папки, рассчитывайте "
            "параметры, сортируйте результаты и находите записи с ошибками или "
            "предупреждениями."
        ),
        (
            "必要に応じてサブフォルダーも走査し、太陽電池の特性値を計算します。"
            "性能順に並べ替え、無効なデータや警告のある記録を確認できます。"
        ),
    ),
    "J-V Metrics and Quality Control": (
        "J-V 参数与质量控制",
        "J-V 參數與品質控管",
        "Параметры J-V и контроль качества",
        "J-V 特性値と品質管理",
    ),
    (
        "Calculate Voc, Jsc, FF, PCE, Vmpp, Jmpp, and Pmax using behavior validated "
        "against the Perovskite Lab Tracker reference implementation."
    ): (
        (
            "计算 Voc、Jsc、FF、PCE、Vmpp、Jmpp 和 Pmax。计算方法已与 Perovskite Lab "
            "Tracker 的参考实现核对。"
        ),
        (
            "計算 Voc、Jsc、FF、PCE、Vmpp、Jmpp 與 Pmax。計算方式已與 Perovskite Lab "
            "Tracker 的參考實作核對。"
        ),
        (
            "Расчёт Voc, Jsc, FF, PCE, Vmpp, Jmpp и Pmax проверен на соответствие "
            "эталонной реализации Perovskite Lab Tracker."
        ),
        (
            "Perovskite Lab Tracker の参照実装と照合した手法で、Voc、Jsc、FF、PCE、Vmpp、"
            "Jmpp、Pmax を計算します。"
        ),
    ),
    "Curve Preview and Comparison": (
        "曲线预览与对比",
        "曲線預覽與比較",
        "Просмотр и сравнение кривых",
        "曲線のプレビューと比較",
    ),
    (
        "Review processed single-device curves, configure plot elements and axis "
        "limits, and compare multiple curves with responsive overlays."
    ): (
        "查看单个器件处理后的曲线，设置图形元素和坐标轴范围，叠加多条曲线进行交互式比较。",
        "檢視單一元件處理後的曲線、設定圖表元素與座標軸範圍，並疊加多條曲線進行互動式比較。",
        (
            "Просматривайте обработанную кривую отдельного образца, настраивайте "
            "оформление и границы осей, накладывайте кривые для сравнения."
        ),
        (
            "処理済みの単一デバイスの曲線を確認し、グラフの要素や軸の範囲を設定して、"
            "複数の曲線を重ねて比較できます。"
        ),
    ),
    "Reproducible Export": (
        "可复现的导出",
        "可重現的匯出",
        "Воспроизводимый экспорт",
        "再現性のある出力",
    ),
    (
        "Export naturally sorted CSV results and copy or save opaque or transparent "
        "PNG/SVG figures without modifying original measurement data."
    ): (
        (
            "按自然顺序导出 CSV 结果，复制或保存带透明或不透明背景的 PNG/SVG 图形。"
            "原始测量数据保持不变。"
        ),
        (
            "依自然順序匯出 CSV 結果，複製或儲存具有透明或不透明背景的 PNG/SVG 圖形。"
            "原始量測資料維持不變。"
        ),
        (
            "Экспортируйте результаты в CSV с естественной сортировкой. Копируйте или "
            "сохраняйте графики PNG/SVG с прозрачным или непрозрачным фоном. Исходные "
            "данные не меняются."
        ),
        (
            "自然順に並べた結果を CSV に出力し、背景が透明または不透明な PNG/SVG "
            "グラフをコピーまたは保存できます。元の測定データは変更されません。"
        ),
    ),
    "System and Application Information": (
        "系统和应用信息",
        "系統與應用程式資訊",
        "Сведения о системе и приложении",
        "システムとアプリの情報",
    ),
    "System Information": (
        "系统信息",
        "系統資訊",
        "Сведения о системе",
        "システム情報",
    ),
    "Version": (
        "版本",
        "版本",
        "Версия",
        "バージョン",
    ),
    "Release channel": (
        "发布渠道",
        "發行管道",
        "Канал выпуска",
        "リリースチャネル",
    ),
    "Release date": (
        "发布日期",
        "發行日期",
        "Дата выпуска",
        "リリース日",
    ),
    "Platform": (
        "系统平台",
        "系統平台",
        "Платформа",
        "プラットフォーム",
    ),
    "Default pixel area": (
        "默认像素面积",
        "預設像素面積",
        "Площадь пикселя по умолчанию",
        "既定のピクセル面積",
    ),
    "Current pixel area": (
        "当前像素面积",
        "目前像素面積",
        "Текущая площадь пикселя",
        "現在のピクセル面積",
    ),
    "Application mode": (
        "应用模式",
        "應用程式模式",
        "Режим работы",
        "動作モード",
    ),
    "Measurement profile": (
        "测量配置",
        "量測設定",
        "Профиль измерения",
        "測定設定",
    ),
    "Settings path": (
        "设置文件路径",
        "設定檔路徑",
        "Путь к настройкам",
        "設定ファイルのパス",
    ),
    "Log path": (
        "日志路径",
        "記錄檔路徑",
        "Путь к журналу",
        "ログのパス",
    ),
    "Executable path": (
        "可执行文件路径",
        "執行檔路徑",
        "Путь к программе",
        "実行ファイルのパス",
    ),
    "Not available": (
        "不可用",
        "無法取得",
        "Нет данных",
        "取得できません",
    ),
    "{voltage}, {current}, voltage inverted, current normal": (
        "{voltage}、{current}，电压取反，电流保留原符号",
        "{voltage}、{current}，電壓反號，電流保留原符號",
        "{voltage}, {current}, знак напряжения изменён, знак тока сохранён",
        "{voltage}、{current}。電圧は符号を反転し、電流は元の符号を維持",
    ),
    "Inverted": (
        "反号",
        "反號",
        "Инвертирован",
        "反転",
    ),
    "Normal": (
        "正常",
        "正常",
        "Обычный",
        "標準",
    ),
    "Processed view only": (
        "仅显示处理后的数据",
        "僅顯示處理後的資料",
        "Только обработанные данные",
        "処理済みデータのみ表示",
    ),
    (
        "A local photovoltaic-data application for scanning measurement folders, "
        "calculating validated J-V metrics, reviewing single and overlaid curves, "
        "performing quality-control checks, and producing reproducible tabular and "
        "graphical exports without modifying the original measurement files."
    ): (
        (
            "在本地扫描测量文件夹，计算经过验证的 J-V 参数，"
            "查看单条或叠加曲线并执行质量检查。可重复导出一致的表格和图形，"
            "原始测量文件保持不变。"
        ),
        (
            "在本機掃描量測資料夾，計算經過驗證的 J-V 參數，檢視單條或疊加曲線，"
            "並執行品質檢查。可重複匯出一致的表格與圖形，原始量測檔案維持不變。"
        ),
        (
            "Приложение обрабатывает данные на компьютере, сканирует папки измерений, "
            "рассчитывает проверенные параметры J-V и контролирует качество. Можно "
            "просматривать и сравнивать кривые, экспортировать таблицы и графики с "
            "воспроизводимыми результатами. Исходные файлы не меняются."
        ),
        (
            "測定フォルダーをローカルで走査し、検証済みの J-V 特性値を計算します。"
            "個別の曲線や重ね合わせた曲線の確認、品質チェック、"
            "再現性のある表やグラフの出力が可能です。元の測定ファイルは変更されません。"
        ),
    ),
    (
        "Scientific J-V behavior is validated against the Perovskite Lab Tracker "
        "reference implementation. J-V Curve Analyzer remains a standalone "
        "application; Perovskite Lab Tracker is not a runtime dependency."
    ): (
        (
            "J-V 分析结果已与 Perovskite Lab Tracker 的参考实现核对。J-V Curve Analyzer "
            "可独立运行，无需安装 "
            "Perovskite Lab Tracker。"
        ),
        (
            "J-V 分析結果已與 Perovskite Lab Tracker 的參考實作核對。J-V Curve Analyzer "
            "可獨立執行，無須安裝 "
            "Perovskite Lab Tracker。"
        ),
        (
            "Алгоритмы анализа J-V сверены с эталонной реализацией Perovskite Lab "
            "Tracker. J-V Curve Analyzer работает самостоятельно и не требует установки "
            "Perovskite Lab Tracker."
        ),
        (
            "J-V 解析の動作は Perovskite Lab Tracker の参照実装と照合済みです。J-V Curve "
            "Analyzer は単独で動作し、"
            "Perovskite Lab Tracker のインストールは不要です。"
        ),
    ),
}
