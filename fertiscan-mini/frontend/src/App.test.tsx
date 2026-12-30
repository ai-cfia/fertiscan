// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import App from "./App"

const availableEngines = {
  engines: [
    {
      id: "minicpm",
      name: "MiniCPM-OCR",
      mode: "mock",
      supports_bounding_boxes: true,
    },
    {
      id: "paddleocr",
      name: "PaddleOCR",
      mode: "mock",
      supports_bounding_boxes: true,
    },
  ],
}

const ocrResult = {
  engine: "minicpm",
  text: "## Label\n<table><tr><td>NPK</td><td>10-10-10</td></tr></table>![image](image-url)",
  boxes: [
    {
      id: "product-name",
      text: "PRODUCT",
      x: 10,
      y: 20,
      width: 40,
      height: 15,
      confidence: 0.98,
    },
  ],
  processing_time_ms: 123,
  raw_sdk_response: {
    choices: [{ message: { content: "## Label" } }],
  },
}

const fetchMock = vi.fn<typeof fetch>()

function response(payload: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: vi.fn().mockResolvedValue(payload),
    text: vi.fn().mockResolvedValue(JSON.stringify(payload)),
  } as unknown as Response
}

async function renderApp() {
  fetchMock.mockResolvedValueOnce(response(availableEngines))
  const user = userEvent.setup({ applyAccept: false })
  render(<App />)
  await screen.findByRole("radio", { name: /MiniCPM-OCR/ })
  return user
}

async function uploadImage(user: ReturnType<typeof userEvent.setup>) {
  const file = new File(["image bytes"], "label.png", { type: "image/png" })
  await user.upload(screen.getByLabelText(/Choose an image/), file)
  return file
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal("fetch", fetchMock)
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    value: vi.fn(() => "blob:label-image"),
  })
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    value: vi.fn(),
  })
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: vi.fn(),
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("FertiScan Mini frontend", () => {
  it("uploads an image, renders OCR text and boxes, and navigates to a selected region", async () => {
    const user = await renderApp()
    const file = await uploadImage(user)
    fetchMock.mockResolvedValueOnce(response(ocrResult))

    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    await waitFor(() => {
      expect(document.querySelector("pre")?.textContent).toBe(
        "Label\nNPK | 10-10-10",
      )
    })
    expect(screen.getByText(/123 ms/)).toBeTruthy()
    expect(screen.getByText("98%")).toBeTruthy()

    const request = fetchMock.mock.calls.find(([url]) => url === "/api/ocr")
    expect(request?.[1]?.method).toBe("POST")
    const body = request?.[1]?.body
    expect(body).toBeInstanceOf(FormData)
    expect((body as FormData).get("engine")).toBe("minicpm")
    expect((body as FormData).get("image")).toBe(file)

    await user.click(
      screen.getByRole("button", { name: "Jump to text region: PRODUCT" }),
    )
    expect(screen.getByText("Selected region: PRODUCT")).toBeTruthy()
    expect(
      screen
        .getByRole("button", { name: /PRODUCT\s*98%/ })
        .getAttribute("aria-pressed"),
    ).toBe("true")

    await user.click(screen.getByLabelText("Show boxes on image"))
    expect(
      screen.queryByRole("button", { name: "Jump to text region: PRODUCT" }),
    ).toBeNull()
  })

  it("shows regulatory-related OCR lines above the unchanged recognized text", async () => {
    const user = await renderApp()
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(
      response({
        ...ocrResult,
        text: [
          "GreenGrow 10-10-10",
          "Guaranteed Analysis",
          "Total Nitrogen (N): 10%",
          "Net weight: 10 kg",
          "Directions for use: Apply to soil.",
          "Keep out of reach of children.",
        ].join("\n"),
      }),
    )

    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    const contentSection = await screen.findByRole("region", {
      name: "Regulation-related label content",
    })
    expect(contentSection.textContent).toContain("GreenGrow 10-10-10")
    expect(contentSection.textContent).toContain("Total Nitrogen (N): 10%")
    expect(contentSection.textContent).toContain("Net weight: 10 kg")
    expect(contentSection.textContent).toContain(
      "Directions for use: Apply to soil.",
    )
    expect(contentSection.textContent).toContain(
      "this is not a compliance assessment",
    )
    expect(
      screen.getByRole("heading", { name: "Recognized text" }),
    ).toBeTruthy()
    expect(document.querySelector("pre")?.textContent).toContain(
      "Keep out of reach of children.",
    )
  })

  it("shows MiniCPM as mock and displays fallback output when vLLM is offline", async () => {
    const offlineEngines = {
      engines: [
        {
          ...availableEngines.engines[0],
          mode: "mock",
          error_message:
            "MiniCPM vLLM is not reachable; mock results are shown instead.",
        },
        availableEngines.engines[1],
      ],
    }
    fetchMock.mockResolvedValueOnce(response(offlineEngines))
    const user = userEvent.setup({ applyAccept: false })
    render(<App />)

    expect(await screen.findByRole("radio", { name: /MiniCPM-OCR/ })).toBeTruthy()
    expect(screen.getByRole("alert").textContent).toContain(
      "vLLM is not reachable",
    )
    expect(
      screen.getByRole("radio", { name: /MiniCPM-OCR/ }).parentElement
        ?.textContent,
    ).toContain("Mock")

    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(
      response({
        ...ocrResult,
        text: "FERTILIZER / ENGRAIS",
        mode: "mock",
        warning: "vLLM is offline; showing mock results.",
      }),
    )
    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "vLLM is offline; showing mock results.",
    )
    expect(document.querySelector("pre")?.textContent).toBe(
      "FERTILIZER / ENGRAIS",
    )
  })

  it("shows raw SDK JSON and copies the currently selected output", async () => {
    const user = await renderApp()
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(response(ocrResult))
    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    await user.click(await screen.findByRole("button", { name: "SDK JSON" }))
    await waitFor(() => {
      expect(document.querySelector("pre")?.textContent).toBe(
        JSON.stringify(ocrResult.raw_sdk_response, null, 2),
      )
    })

    await user.click(screen.getByRole("button", { name: "Copy SDK JSON" }))
    expect(await screen.findByText("SDK JSON copied.")).toBeTruthy()

    await user.click(screen.getByRole("button", { name: "Plain text" }))
    await user.click(screen.getByRole("button", { name: "Copy plain text" }))
    expect(await screen.findByText("Plain text copied.")).toBeTruthy()
  })

  it("submits the selected engine and disables SDK JSON when none is returned", async () => {
    const user = await renderApp()
    await user.click(screen.getByRole("radio", { name: /PaddleOCR/ }))
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(
      response({
        ...ocrResult,
        engine: "paddleocr",
        boxes: null,
        raw_sdk_response: null,
      }),
    )

    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    const request = fetchMock.mock.calls.find(([url]) => url === "/api/ocr")
    expect((request?.[1]?.body as FormData).get("engine")).toBe("paddleocr")
    await waitFor(() => {
      expect(document.querySelector("pre")?.textContent).toBe(
        "Label\nNPK | 10-10-10",
      )
    })
    expect(screen.getByRole("button", { name: "SDK JSON" }).hasAttribute("disabled")).toBe(
      true,
    )
  })

  it.each([
    [
      "unsupported file types",
      new File(["not an image"], "label.txt", { type: "text/plain" }),
      "Choose a JPEG, PNG, or WebP image file to continue.",
    ],
    [
      "oversized images",
      new File([new Uint8Array(10 * 1024 * 1024 + 1)], "large.png", {
        type: "image/png",
      }),
      "The image must be no larger than 10 MB.",
    ],
  ])("rejects %s before submitting", async (_case, file, message) => {
    const user = await renderApp()
    await user.upload(screen.getByLabelText(/Choose an image/), file)

    expect(screen.getByRole("alert").textContent).toBe(message)
    expect(screen.getByRole("button", { name: "Run OCR" }).hasAttribute("disabled")).toBe(
      true,
    )
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it("shows backend error details and allows the pending state to clear", async () => {
    const user = await renderApp()
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(response({ detail: "OCR service unavailable" }, 503))

    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "OCR service unavailable",
    )
    expect(screen.getByRole("button", { name: "Run OCR" }).hasAttribute("disabled")).toBe(
      false,
    )
  })

  it("rejects malformed OCR responses instead of displaying them", async () => {
    const user = await renderApp()
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(response({ engine: "minicpm", text: 42 }))

    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "The backend returned an invalid OCR response.",
    )
    expect(screen.queryByText("42")).toBeNull()
  })

  it("reports invalid engine lists and supports switching language", async () => {
    fetchMock.mockResolvedValueOnce(response({ engines: [{ id: "unknown" }] }))
    const user = userEvent.setup({ applyAccept: false })
    render(<App />)

    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "The backend returned an invalid engine list.",
    )
    expect(screen.getByText("No OCR engines are currently available.")).toBeTruthy()

    await user.click(screen.getByRole("button", { name: "FR" }))
    expect(
      screen.getByRole("heading", { name: "Lire une étiquette d’engrais" }),
    ).toBeTruthy()
  })

  it("removes the image and result when the user clears the upload", async () => {
    const user = await renderApp()
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(response(ocrResult))
    await user.click(screen.getByRole("button", { name: "Run OCR" }))
    await waitFor(() => {
      expect(document.querySelector("pre")?.textContent).toBe(
        "Label\nNPK | 10-10-10",
      )
    })

    await user.click(screen.getByRole("button", { name: "Remove image" }))

    expect(screen.queryByText("label.png")).toBeNull()
    expect(document.querySelector("pre")).toBeNull()
    expect(screen.getByText("Your image preview will appear here.")).toBeTruthy()
  })

  it("activates a text region with the keyboard", async () => {
    const user = await renderApp()
    await uploadImage(user)
    fetchMock.mockResolvedValueOnce(response(ocrResult))
    await user.click(screen.getByRole("button", { name: "Run OCR" }))

    const imageBox = await screen.findByRole("button", {
      name: "Jump to text region: PRODUCT",
    })
    fireEvent.keyDown(imageBox, { key: "Enter" })

    expect(screen.getByText("Selected region: PRODUCT")).toBeTruthy()
  })
})
