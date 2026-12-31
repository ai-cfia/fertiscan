// Main React UI: image upload, engine selection, OCR output, and box interactions.

import { useEffect, useRef, useState } from "react"

type Language = "en" | "fr"
type Engine = "minicpm" | "paddleocr"
type OutputView = "plain" | "json"
type RegulatoryContentGroupId =
  | "identity"
  | "analysis"
  | "quantity"
  | "directions"
  | "other"

type RegulatoryContentGroup = {
  id: RegulatoryContentGroupId
  title: string
  lines: string[]
}

type EngineInfo = {
  id: Engine
  name: string
  mode: "mock" | "live"
  supports_bounding_boxes: boolean
  error_message?: string | null
}

type TextBox = {
  id: string
  text: string
  x: number
  y: number
  width: number
  height: number
  confidence?: number | null
}

type OcrResult = {
  engine: Engine
  text: string
  boxes?: TextBox[] | null
  processingTimeMs: number
  rawSdkResponse: Record<string, unknown> | null
}

type OcrApiResponse = {
  engine: Engine
  text: string
  mode?: "mock" | "live"
  boxes?: TextBox[] | null
  processing_time_ms: number
  raw_sdk_response?: Record<string, unknown> | null
  warning?: string | null
}

/** Narrow unknown JSON values to plain records before reading their fields. */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null
}

/** Check whether a value is one of the frontend's supported engine IDs. */
function isEngine(value: unknown): value is Engine {
  return value === "minicpm" || value === "paddleocr"
}

/** Validate one OCR engine entry returned by the backend. */
function isEngineInfo(value: unknown): value is EngineInfo {
  return (
    isRecord(value) &&
    isEngine(value.id) &&
    typeof value.name === "string" &&
    (value.mode === "mock" || value.mode === "live") &&
    typeof value.supports_bounding_boxes === "boolean" &&
    (value.error_message === undefined ||
      value.error_message === null ||
      typeof value.error_message === "string")
  )
}

/** Validate the engine-list response before using it in the UI. */
function isEnginesResponse(
  value: unknown,
): value is { engines: EngineInfo[] } {
  return (
    isRecord(value) &&
    Array.isArray(value.engines) &&
    value.engines.every(isEngineInfo)
  )
}

/** Validate one OCR box returned by the backend. */
function isTextBox(value: unknown): value is TextBox {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.text === "string" &&
    typeof value.x === "number" &&
    typeof value.y === "number" &&
    typeof value.width === "number" &&
    typeof value.height === "number" &&
    (value.confidence === undefined ||
      value.confidence === null ||
      typeof value.confidence === "number")
  )
}

/** Validate the OCR API payload before storing it as a result. */
function isOcrApiResponse(value: unknown): value is OcrApiResponse {
  return (
    isRecord(value) &&
    isEngine(value.engine) &&
    typeof value.text === "string" &&
    (value.boxes === undefined ||
      value.boxes === null ||
      (Array.isArray(value.boxes) && value.boxes.every(isTextBox))) &&
    typeof value.processing_time_ms === "number" &&
    (value.mode === undefined ||
      value.mode === "mock" ||
      value.mode === "live") &&
    (value.raw_sdk_response === undefined ||
      value.raw_sdk_response === null ||
      isRecord(value.raw_sdk_response)) &&
    (value.warning === undefined ||
      value.warning === null ||
      typeof value.warning === "string")
  )
}

/** Convert OCR HTML/Markdown-like text into readable text for display and copy. */
function toPlainText(markup: string): string {
  const textWithoutImageLinks = markup.replace(
    /!\[([^\]]*)\]\([^)]+\)/g,
    (_match, altText: string) =>
      altText.trim().toLowerCase() === "image" ? "" : altText,
  )
  const parsed = new DOMParser().parseFromString(
    textWithoutImageLinks,
    "text/html",
  )

  /** Preserve text and line breaks while flattening HTML table rows. */
  const readNode = (node: Node): string => {
    if (node.nodeType === Node.TEXT_NODE) {
      return node.textContent ?? ""
    }
    if (!(node instanceof Element)) {
      return ""
    }

    const tag = node.tagName.toLowerCase()
    if (tag === "br") {
      return "\n"
    }
    if (tag === "tr") {
      const cells = Array.from(node.children)
        .map((cell) => readNode(cell).trim())
        .filter(Boolean)
      return `${cells.join(" | ")}\n`
    }

    const content = Array.from(node.childNodes).map(readNode).join("")
    if (
      ["div", "p", "section", "table", "ul", "ol", "li", "h1", "h2", "h3"].includes(
        tag,
      )
    ) {
      return `${content.trim()}\n`
    }
    return content
  }

  return Array.from(parsed.body.childNodes)
    .map(readNode)
    .join("")
    .replace(/^#{1,6}\s*/gm, "")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim()
}

/** Group recognized lines by topic without interpreting regulatory compliance. */
function groupRegulatoryContent(
  text: string,
  labels: Record<RegulatoryContentGroupId, string>,
): RegulatoryContentGroup[] {
  const groups: RegulatoryContentGroup[] = [
    { id: "identity", title: labels.identity, lines: [] },
    { id: "analysis", title: labels.analysis, lines: [] },
    { id: "quantity", title: labels.quantity, lines: [] },
    { id: "directions", title: labels.directions, lines: [] },
    { id: "other", title: labels.other, lines: [] },
  ]
  const patterns: Record<RegulatoryContentGroupId, RegExp> = {
    identity:
      /\b(product name|brand|manufacturer|manufactured by|registrant|registration|registered|lot|batch|grade|imported by|imported for|nom du produit|marque|fabricant|num[eé]ro d['’ ]enregistrement|num[eé]ro de lot|import[eé] par|import[eé] pour)\b|\b\d{1,3}-\d{1,3}-\d{1,3}\b/i,
    analysis:
      /\b(guaranteed analysis|analysis|analyse garantie|analyse|nutrient|nitrogen|phosph(?:ate|orus|oric)|potash|potassium|calcium|magnesium|sulph?ur|boron|chlorine|copper|iron|manganese|molybdenum|zinc|microorganism|microbe|viable cells|cfu|organic matter|moisture|neutralizing value|élément nutritif|azote|phosphate|potasse|calcium|magnésium|soufre|bore|chlore|cuivre|fer|manganèse|zinc|matière organique|humidité)\b/i,
    quantity:
      /\b(net weight|weight|volume|net contents|mass|poids|contenance|kg|mg|ml|g|lit(?:re|er)s?|oz|lbs?)\b/i,
    directions:
      /\b(directions? for use|apply|application|caution|warning|precaution|keep out of reach|avoid contact|hazard|mode d['’ ]emploi|appliquer|mise en garde|attention|précaution|avertissement)\b/i,
    other:
      /\b(expir(?:y|ation)|best before|exempt|mixture|ingredient|component|origin|country of origin|place of manufacture|date limite|expiration|exempté|mélange|ingrédient|origine|lieu de fabrication)\b/i,
  }

  for (const line of toPlainText(text).split("\n")) {
    const cleanedLine = line.trim().replace(/^[|•*-]\s*/, "").trim()
    if (!cleanedLine) continue

    const group =
      groups.find(
        ({ id }) => id !== "other" && patterns[id].test(cleanedLine),
      ) ?? groups.find(({ id }) => id === "other")
    group?.lines.push(cleanedLine)
  }

  return groups
}

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024
const ACCEPTED_IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"]

const copy = {
  en: {
    title: "Read a fertilizer label",
    intro:
      "Upload a label image, choose an OCR engine, and inspect its recognized text.",
    language: "Language",
    uploadTitle: "Label image",
    uploadHelp: "JPEG, PNG, or WebP · Up to 10 MB",
    chooseImage: "Choose an image",
    replaceImage: "Choose a different image",
    noImage: "Your image preview will appear here.",
    engineTitle: "OCR engine",
    engineLoading: "Loading available engines…",
    noEngines: "No OCR engines are currently available.",
    mockMode: "Mock",
    liveMode: "Live",
    run: "Run OCR",
    running: "Reading image…",
    mockNotice:
      "Demo mode: the backend returns sample results, not live OCR.",
    liveNotice: "Live OCR: the selected engine processes the uploaded image.",
    regulatoryContentTitle: "Regulation-related label content",
    regulatoryContentNote:
      "Recognized text grouped by topic for convenience; this is not a compliance assessment.",
    contentIdentity: "Product identity and registration",
    contentAnalysis: "Guaranteed analysis and nutrients",
    contentQuantity: "Quantity and lot details",
    contentDirections: "Directions and precautions",
    contentOther: "Other recognized label content",
    noGroupedContent: "No text recognized in this group.",
    resultTitle: "Recognized text",
    plainText: "Plain text",
    sdkJson: "SDK JSON",
    outputFormat: "Output format",
    copyPlainText: "Copy plain text",
    copySdkJson: "Copy SDK JSON",
    plainTextCopied: "Plain text copied.",
    sdkJsonCopied: "SDK JSON copied.",
    copyFailed: "Could not copy the selected output to the clipboard.",
    noResult: "Run OCR to see a sample result.",
    boxesToggle: "Show boxes on image",
    jumpToRegion: "Jump to text region",
    boxesTitle: "Text regions",
    noBoxes: "This engine did not return text boxes.",
    processingTime: "Processing time",
    backendUnavailable: "Cannot reach the Mini backend. Is it running on port 8001?",
    engineLoadFailed: "Could not load OCR engines.",
    ocrRequestFailed: "The OCR request failed.",
    invalidEngineResponse: "The backend returned an invalid engine list.",
    invalidOcrResponse: "The backend returned an invalid OCR response.",
    errorUnsupported:
      "Choose a JPEG, PNG, or WebP image file to continue.",
    errorTooLarge: "The image must be no larger than 10 MB.",
    clear: "Remove image",
    selectedRegion: "Selected region",
  },
  fr: {
    title: "Lire une étiquette d’engrais",
    intro:
      "Téléversez une image d’étiquette, choisissez un moteur OCR et consultez le texte reconnu.",
    language: "Langue",
    uploadTitle: "Image de l’étiquette",
    uploadHelp: "JPEG, PNG ou WebP · 10 Mo maximum",
    chooseImage: "Choisir une image",
    replaceImage: "Choisir une autre image",
    noImage: "L’aperçu de l’image apparaîtra ici.",
    engineTitle: "Moteur OCR",
    engineLoading: "Chargement des moteurs disponibles…",
    noEngines: "Aucun moteur OCR n’est disponible pour le moment.",
    mockMode: "Simulé",
    liveMode: "Réel",
    run: "Lancer l’OCR",
    running: "Lecture de l’image…",
    mockNotice:
      "Mode démo : le serveur retourne des exemples, pas des résultats OCR réels.",
    liveNotice: "OCR réel : le moteur sélectionné traite l’image téléversée.",
    regulatoryContentTitle: "Contenu de l’étiquette lié à la réglementation",
    regulatoryContentNote:
      "Le texte reconnu est regroupé par sujet pour faciliter la consultation; il ne s’agit pas d’une évaluation de conformité.",
    contentIdentity: "Identité du produit et enregistrement",
    contentAnalysis: "Analyse garantie et éléments nutritifs",
    contentQuantity: "Quantité et renseignements sur le lot",
    contentDirections: "Mode d’emploi et précautions",
    contentOther: "Autre contenu reconnu de l’étiquette",
    noGroupedContent: "Aucun texte reconnu dans ce groupe.",
    resultTitle: "Texte reconnu",
    plainText: "Texte brut",
    sdkJson: "JSON du SDK",
    outputFormat: "Format de sortie",
    copyPlainText: "Copier le texte brut",
    copySdkJson: "Copier le JSON du SDK",
    plainTextCopied: "Texte brut copié.",
    sdkJsonCopied: "JSON du SDK copié.",
    copyFailed: "Impossible de copier le contenu sélectionné.",
    noResult: "Lancez l’OCR pour voir un exemple de résultat.",
    boxesToggle: "Afficher les zones sur l’image",
    jumpToRegion: "Aller à la zone de texte",
    boxesTitle: "Zones de texte",
    noBoxes: "Ce moteur n’a pas retourné de zones de texte.",
    processingTime: "Durée de traitement",
    backendUnavailable: "Impossible de joindre le serveur Mini. Est-il démarré sur le port 8001 ?",
    engineLoadFailed: "Impossible de charger les moteurs OCR.",
    ocrRequestFailed: "La requête OCR a échoué.",
    invalidEngineResponse: "Le serveur a retourné une liste de moteurs invalide.",
    invalidOcrResponse: "Le serveur a retourné une réponse OCR invalide.",
    errorUnsupported:
      "Choisissez une image JPEG, PNG ou WebP pour continuer.",
    errorTooLarge: "L’image doit faire 10 Mo ou moins.",
    clear: "Supprimer l’image",
    selectedRegion: "Zone sélectionnée",
  },
} satisfies Record<Language, Record<string, string>>

/** Render the upload workflow, OCR results, image boxes, and output controls. */
function App() {
  const [language, setLanguage] = useState<Language>("en")
  const [engine, setEngine] = useState<Engine>("minicpm")
  const [engines, setEngines] = useState<EngineInfo[]>([])
  const [isLoadingEngines, setIsLoadingEngines] = useState(true)
  const [imageFile, setImageFile] = useState<File | null>(null)
  const [imageUrl, setImageUrl] = useState<string | null>(null)
  const [imageDimensions, setImageDimensions] = useState<{
    width: number
    height: number
  } | null>(null)
  const [result, setResult] = useState<OcrResult | null>(null)
  const [isRunning, setIsRunning] = useState(false)
  const [outputView, setOutputView] = useState<OutputView>("plain")
  const [copyStatus, setCopyStatus] = useState<string | null>(null)
  const [showBoxes, setShowBoxes] = useState(true)
  const [selectedBoxId, setSelectedBoxId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const regionButtonRefs = useRef(new Map<string, HTMLButtonElement>())
  const t = copy[language]

  useEffect(() => {
    if (!imageFile) {
      setImageUrl(null)
      return
    }

    const objectUrl = URL.createObjectURL(imageFile)
    setImageUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [imageFile])

  useEffect(() => {
    const controller = new AbortController()

    /** Fetch and validate available OCR engines, reporting request failures. */
    const loadEngines = async () => {
      try {
        const response = await fetch("/api/engines", {
          signal: controller.signal,
        })
        if (!response.ok) {
          throw new Error(`${t.engineLoadFailed} (HTTP ${response.status})`)
        }

        const payload: unknown = await response.json()
        if (!isEnginesResponse(payload)) {
          throw new Error(t.invalidEngineResponse)
        }

        setEngines(payload.engines)
        setError(
          payload.engines.find((availableEngine) => availableEngine.id === "minicpm")
            ?.error_message ?? null,
        )
        setEngine((currentEngine) =>
          payload.engines.some(
            (availableEngine) => availableEngine.id === currentEngine,
          )
            ? currentEngine
            : (payload.engines[0]?.id ?? currentEngine),
        )
      } catch (caughtError) {
        if (controller.signal.aborted) return

        setEngines([])
        setError(
          caughtError instanceof TypeError
            ? t.backendUnavailable
            : caughtError instanceof Error
              ? caughtError.message
              : t.engineLoadFailed,
        )
      } finally {
        if (!controller.signal.aborted) {
          setIsLoadingEngines(false)
        }
      }
    }

    void loadEngines()
    return () => controller.abort()
  }, [
    t.backendUnavailable,
    t.engineLoadFailed,
    t.invalidEngineResponse,
  ])

  /** Clear previous results and accept only supported, size-limited images. */
  const handleFile = (file: File | undefined) => {
    setError(null)
    setResult(null)
    setImageDimensions(null)
    setOutputView("plain")
    setCopyStatus(null)
    setSelectedBoxId(null)

    if (!file) return
    if (!ACCEPTED_IMAGE_TYPES.includes(file.type)) {
      setImageFile(null)
      setError(t.errorUnsupported)
      return
    }
    if (file.size > MAX_FILE_SIZE_BYTES) {
      setImageFile(null)
      setError(t.errorTooLarge)
      return
    }

    setImageFile(file)
  }

  /** Submit the selected image and engine to the OCR backend. */
  const handleRunOcr = async () => {
    if (!imageFile || isLoadingEngines || engines.length === 0) return

    setIsRunning(true)
    setError(null)
    setCopyStatus(null)
    setSelectedBoxId(null)

    try {
      const formData = new FormData()
      formData.append("image", imageFile)
      formData.append("engine", engine)

      const response = await fetch("/api/ocr", {
        method: "POST",
        body: formData,
      })
      if (!response.ok) {
        let serverDetail: string | undefined
        try {
          const errorPayload: unknown = JSON.parse(await response.text())
          if (isRecord(errorPayload) && typeof errorPayload.detail === "string") {
            serverDetail = errorPayload.detail
          }
        } catch (caughtError) {
          if (!(caughtError instanceof SyntaxError)) throw caughtError
        }
        throw new Error(
          serverDetail ?? `${t.ocrRequestFailed} (HTTP ${response.status})`,
        )
      }

      const payload: unknown = await response.json()
      if (!isOcrApiResponse(payload)) {
        throw new Error(t.invalidOcrResponse)
      }

      setResult({
        engine: payload.engine,
        text: payload.text,
        boxes: payload.boxes,
        processingTimeMs: payload.processing_time_ms,
        rawSdkResponse: payload.raw_sdk_response ?? null,
      })
      const responseMode = payload.mode
      if (responseMode) {
        setEngines((availableEngines) =>
          availableEngines.map((availableEngine) =>
            availableEngine.id === payload.engine
              ? { ...availableEngine, mode: responseMode }
              : availableEngine,
          ),
        )
      }
      setError(payload.warning ?? null)
    } catch (caughtError) {
      setError(
        caughtError instanceof TypeError
          ? t.backendUnavailable
          : caughtError instanceof Error
            ? caughtError.message
            : t.ocrRequestFailed,
      )
    } finally {
      setIsRunning(false)
    }
  }

  /** Clear the selected image, result, selection, and displayed errors. */
  const clearImage = () => {
    setImageFile(null)
    setResult(null)
    setImageDimensions(null)
    setOutputView("plain")
    setCopyStatus(null)
    setError(null)
    setSelectedBoxId(null)
  }

  /** Select a box and move keyboard focus and the viewport to its text region. */
  const jumpToRegion = (boxId: string) => {
    setSelectedBoxId(boxId)
    const regionButton = regionButtonRefs.current.get(boxId)
    regionButton?.scrollIntoView({ behavior: "smooth", block: "center" })
    regionButton?.focus({ preventScroll: true })
  }

  /** Copy the active plain-text or SDK JSON output to the clipboard. */
  const handleCopyOutput = async () => {
    if (!result) return

    const isJson = outputView === "json" && result.rawSdkResponse !== null
    const output = isJson
      ? JSON.stringify(result.rawSdkResponse, null, 2)
      : toPlainText(result.text)

    try {
      await navigator.clipboard.writeText(output)
      setCopyStatus(isJson ? t.sdkJsonCopied : t.plainTextCopied)
    } catch {
      setCopyStatus(t.copyFailed)
    }
  }

  const resultBoxes = result?.boxes ?? []
  const selectedBox = resultBoxes.find((box) => box.id === selectedBoxId)
  const selectedEngine = engines.find(
    (availableEngine) => availableEngine.id === engine,
  )
  const engineNotice =
    selectedEngine?.mode === "live" ? t.liveNotice : t.mockNotice

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="FertiScan Mini home">
          <span>FertiScan Mini</span>
        </a>
        <div className="language-control" aria-label={t.language}>
          <span>{t.language}</span>
          <button
            type="button"
            className={language === "en" ? "language-button active" : "language-button"}
            aria-pressed={language === "en"}
            onClick={() => setLanguage("en")}
          >
            EN
          </button>
          <button
            type="button"
            className={language === "fr" ? "language-button active" : "language-button"}
            aria-pressed={language === "fr"}
            onClick={() => setLanguage("fr")}
          >
            FR
          </button>
        </div>
      </header>

      <section className="intro">
        <h1>{t.title}</h1>
        <p className="intro-copy">{t.intro}</p>
      </section>

      <section className="workspace" aria-label={t.title}>
        <div className="controls-panel">
          <section className="control-section">
            <h2>{t.uploadTitle}</h2>
            <p className="muted">{t.uploadHelp}</p>
            <input
              id="label-image"
              className="visually-hidden"
              type="file"
              accept={ACCEPTED_IMAGE_TYPES.join(",")}
              onChange={(event) => handleFile(event.currentTarget.files?.[0])}
            />
            <label className="file-picker" htmlFor="label-image">
              <span className="upload-icon" aria-hidden="true">
                ↑
              </span>
              <span>{imageFile ? t.replaceImage : t.chooseImage}</span>
            </label>
            {imageFile && (
              <div className="file-summary">
                <span className="file-name" title={imageFile.name}>
                  {imageFile.name}
                </span>
                <button type="button" className="text-button" onClick={clearImage}>
                  {t.clear}
                </button>
              </div>
            )}
          </section>

          <section className="control-section">
            <h2>{t.engineTitle}</h2>
            <fieldset className="engine-list">
              <legend className="visually-hidden">{t.engineTitle}</legend>
              {isLoadingEngines ? (
                <p className="muted" role="status">
                  {t.engineLoading}
                </p>
              ) : engines.length === 0 ? (
                <p className="muted" role="status">
                  {t.noEngines}
                </p>
              ) : (
                engines.map((availableEngine) => (
                  <label
                    key={availableEngine.id}
                    className={
                      engine === availableEngine.id
                        ? "engine-option selected"
                        : "engine-option"
                    }
                  >
                    <input
                      type="radio"
                      name="engine"
                      value={availableEngine.id}
                      checked={engine === availableEngine.id}
                      disabled={isRunning}
                      onChange={() => {
                        setEngine(availableEngine.id)
                        setError(availableEngine.error_message ?? null)
                        setResult(null)
                        setOutputView("plain")
                        setCopyStatus(null)
                      }}
                    />
                    <span className="radio-indicator" aria-hidden="true" />
                    <span className="engine-copy">
                      <strong>{availableEngine.name}</strong>
                      <small>
                        {availableEngine.mode === "live" ? t.liveMode : t.mockMode}
                      </small>
                    </span>
                  </label>
                ))
              )}
            </fieldset>
          </section>

          <div className="control-actions">
            <button
              type="button"
              className="primary-button"
              disabled={
                !imageFile ||
                isRunning ||
                isLoadingEngines ||
                engines.length === 0
              }
              onClick={handleRunOcr}
            >
              {isRunning ? t.running : t.run}
            </button>
            <p className="mock-notice">
              <span aria-hidden="true">ⓘ</span> {engineNotice}
            </p>
            {error && (
              <p className="error-message" role="alert">
                {error}
              </p>
            )}
          </div>
        </div>

        <div className="results-panel">
          <section className="preview-section">
            <div className="section-heading">
              <h2>{t.uploadTitle}</h2>
              {result?.boxes && result.boxes.length > 0 && (
                <label className="toggle-control">
                  <input
                    type="checkbox"
                    checked={showBoxes}
                    onChange={(event) => setShowBoxes(event.currentTarget.checked)}
                  />
                  <span>{t.boxesToggle}</span>
                </label>
              )}
            </div>
            <div className="image-preview">
              {imageUrl ? (
                <div className="image-frame">
                  <img
                    src={imageUrl}
                    alt={imageFile?.name ?? t.uploadTitle}
                    onLoad={(event) =>
                      setImageDimensions({
                        width: event.currentTarget.naturalWidth,
                        height: event.currentTarget.naturalHeight,
                      })
                    }
                  />
                  {showBoxes && result?.boxes && (
                    <svg
                      className="box-overlay"
                      viewBox={`0 0 ${imageDimensions?.width ?? 100} ${imageDimensions?.height ?? 100}`}
                      preserveAspectRatio="xMidYMid meet"
                    >
                      {result.boxes.map((box) => (
                        <rect
                          key={box.id}
                          className={
                            selectedBoxId === box.id
                              ? "ocr-box selected"
                              : "ocr-box"
                          }
                          role="button"
                          tabIndex={0}
                          aria-label={`${t.jumpToRegion}: ${toPlainText(box.text)}`}
                          aria-pressed={selectedBoxId === box.id}
                          onClick={() => jumpToRegion(box.id)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault()
                              jumpToRegion(box.id)
                            }
                          }}
                          x={(box.x * (imageDimensions?.width ?? 100)) / 100}
                          y={(box.y * (imageDimensions?.height ?? 100)) / 100}
                          width={
                            (box.width * (imageDimensions?.width ?? 100)) / 100
                          }
                          height={
                            (box.height * (imageDimensions?.height ?? 100)) / 100
                          }
                          vectorEffect="non-scaling-stroke"
                        />
                      ))}
                    </svg>
                  )}
                </div>
              ) : (
                <div className="empty-preview">
                  <span className="empty-image-icon" aria-hidden="true">
                    ▧
                  </span>
                  <p>{t.noImage}</p>
                </div>
              )}
            </div>
          </section>

          <section className="text-result-section">
            {result && (
              <section
                className="regulatory-content"
                aria-labelledby="regulatory-content-title"
              >
                <div className="section-heading">
                  <h2 id="regulatory-content-title">
                    {t.regulatoryContentTitle}
                  </h2>
                </div>
                <p className="muted">{t.regulatoryContentNote}</p>
                <div className="regulatory-content-groups">
                  {groupRegulatoryContent(result.text, {
                    identity: t.contentIdentity,
                    analysis: t.contentAnalysis,
                    quantity: t.contentQuantity,
                    directions: t.contentDirections,
                    other: t.contentOther,
                  }).map((group) => (
                    <section key={group.id}>
                      <h3>{group.title}</h3>
                      {group.lines.length > 0 ? (
                        <ul>
                          {group.lines.map((line, index) => (
                            <li key={`${group.id}-${index}`}>{line}</li>
                          ))}
                        </ul>
                      ) : (
                        <p className="muted">{t.noGroupedContent}</p>
                      )}
                    </section>
                  ))}
                </div>
              </section>
            )}
            <section className="recognized-result">
              <div className="section-heading">
                <h2>{t.resultTitle}</h2>
                {result && (
                  <span className="engine-badge">
                    {engines.find(
                      (availableEngine) => availableEngine.id === result.engine,
                    )?.name ?? result.engine}
                  </span>
                )}
              </div>
              {result && (
                <div className="output-controls">
                  <div
                    className="output-toggle"
                    role="group"
                    aria-label={t.outputFormat}
                  >
                    <button
                      type="button"
                      className={outputView === "plain" ? "active" : ""}
                      aria-pressed={outputView === "plain"}
                      onClick={() => {
                        setOutputView("plain")
                        setCopyStatus(null)
                      }}
                    >
                      {t.plainText}
                    </button>
                    <button
                      type="button"
                      className={outputView === "json" ? "active" : ""}
                      aria-pressed={outputView === "json"}
                      disabled={!result.rawSdkResponse}
                      onClick={() => {
                        setOutputView("json")
                        setCopyStatus(null)
                      }}
                    >
                      {t.sdkJson}
                    </button>
                  </div>
                  <button
                    type="button"
                    className="copy-button"
                    aria-label={
                      outputView === "json" ? t.copySdkJson : t.copyPlainText
                    }
                    title={
                      outputView === "json" ? t.copySdkJson : t.copyPlainText
                    }
                    onClick={() => void handleCopyOutput()}
                  >
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <rect x="8" y="8" width="12" height="13" rx="2" />
                      <path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3" />
                    </svg>
                  </button>
                </div>
              )}
              {result ? (
                outputView === "json" && result.rawSdkResponse ? (
                  <pre className="recognized-text raw-json">
                    {JSON.stringify(result.rawSdkResponse, null, 2)}
                  </pre>
                ) : (
                  <pre className="recognized-text">
                    {toPlainText(result.text)}
                  </pre>
                )
              ) : (
                <div className="empty-result">
                  <p>{t.noResult}</p>
                </div>
              )}
              {copyStatus && (
                <p className="copy-status" role="status">
                  {copyStatus}
                </p>
              )}
            </section>

            {result?.boxes && result.boxes.length > 0 && (
              <div className="text-regions">
                <div className="section-heading">
                  <h2>{t.boxesTitle}</h2>
                </div>
                <ul>
                  {result.boxes.map((box) => (
                    <li key={box.id}>
                      <button
                        ref={(element) => {
                          if (element) {
                            regionButtonRefs.current.set(box.id, element)
                          } else {
                            regionButtonRefs.current.delete(box.id)
                          }
                        }}
                        type="button"
                        className={
                          selectedBoxId === box.id
                            ? "region-button selected"
                            : "region-button"
                        }
                        aria-pressed={selectedBoxId === box.id}
                        onClick={() =>
                          setSelectedBoxId((current) =>
                            current === box.id ? null : box.id,
                          )
                        }
                      >
                        <span>{toPlainText(box.text)}</span>
                        {typeof box.confidence === "number" && (
                          <small>{Math.round(box.confidence * 100)}%</small>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
                {selectedBox && (
                  <p className="selected-region">
                    {t.selectedRegion}: {toPlainText(selectedBox.text)}
                  </p>
                )}
              </div>
            )}

            {result?.boxes?.length === 0 && (
              <p className="muted">{t.noBoxes}</p>
            )}
            {result && (
              <p className="processing-time">
                {t.processingTime}: {result.processingTimeMs} ms
              </p>
            )}
          </section>
        </div>
      </section>
      <footer className="page-footer">
        <span>FertiScan Mini</span>
        <span>{engineNotice}</span>
      </footer>
    </main>
  )
}

export default App
