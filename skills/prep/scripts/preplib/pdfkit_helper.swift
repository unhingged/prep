// PDFKit helper for prep, compiled on first use (macOS only).
//
//   pdfkit-helper lines  <file.pdf>   text lines with font, position and cells, as JSON
//   pdfkit-helper render <file.pdf>   page crops to PNG; jobs as JSON on stdin
//
// Coordinates are points from the page's top-left corner.

import AppKit
import Foundation
import ImageIO
import PDFKit
import UniformTypeIdentifiers

struct Run: Codable { let text: String; let bold: Bool; let italic: Bool }
struct Cell: Codable { let text: String; let x: Double; let maxX: Double }
struct Line: Codable {
    let text: String; let size: Double; let bold: Bool; let italic: Bool; let thin: Bool
    let x: Double; let y: Double; let w: Double; let h: Double
    let cells: [Cell]; let runs: [Run]
}
struct Page: Codable { let w: Double; let h: Double; let lines: [Line] }
struct Job: Codable { let page: Int; let x: Double; let y: Double; let w: Double; let h: Double; let scale: Double; let out: String }

func style(_ font: NSFont?) -> (size: Double, bold: Bool, italic: Bool, thin: Bool) {
    guard let f = font else { return (0, false, false, false) }
    let name = f.fontName.lowercased()
    let traits = f.fontDescriptor.symbolicTraits
    let bold = traits.contains(.bold) || ["bold", "semibold", "heavy", "black", "demi"].contains { name.contains($0) }
    let italic = traits.contains(.italic) || name.contains("italic") || name.contains("oblique")
    let thin = ["thin", "light", "hairline"].contains { name.contains($0) }
    return (Double(f.pointSize), bold, italic, thin)
}

// Line selections carry their own text, bounds and fonts. (characterBounds(at:)
// drifts from page.string's indices; word selections found by text do not.)
func readLines(_ doc: PDFDocument) -> [Page] {
    var pages: [Page] = []
    for p in 0..<doc.pageCount {
        guard let page = doc.page(at: p) else { continue }
        let box = page.bounds(for: .mediaBox)
        let str = (page.string ?? "") as NSString
        var lines: [Line] = []
        var cursor = 0
        for sel in page.selection(for: box)?.selectionsByLine() ?? [] {
            guard let raw = sel.string else { continue }
            let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            if text.isEmpty { continue }
            let b = sel.bounds(for: page)

            // font: the style most characters have; runs keep emphasis
            var runs: [Run] = []
            var tally: [String: (Int, (Double, Bool, Bool, Bool))] = [:]
            if let a = sel.attributedString {
                a.enumerateAttribute(.font, in: NSRange(location: 0, length: a.length)) { value, r, _ in
                    let s = style(value as? NSFont)
                    let key = "\(s.size)-\(s.bold)-\(s.italic)-\(s.thin)"
                    tally[key] = ((tally[key]?.0 ?? 0) + r.length, (s.size, s.bold, s.italic, s.thin))
                    let t = (a.string as NSString).substring(with: r)
                    if let last = runs.last, last.bold == s.bold, last.italic == s.italic {
                        runs[runs.count - 1] = Run(text: last.text + t, bold: s.bold, italic: s.italic)
                    } else {
                        runs.append(Run(text: t, bold: s.bold, italic: s.italic))
                    }
                }
            }
            let main = tally.values.max { $0.0 < $1.0 }?.1 ?? (Double(b.height) * 0.8, false, false, false)

            // cells: split where the gap between two words is far wider than a space
            var cells: [Cell] = []
            let found = str.range(of: text, options: [], range: NSRange(location: cursor, length: str.length - cursor))
            if found.location != NSNotFound {
                cursor = found.location + found.length
                var current: (text: String, x: Double, maxX: Double)? = nil
                var i = found.location
                for word in text.split(separator: " ", omittingEmptySubsequences: false) {
                    let n = word.utf16.count
                    defer { i += n + 1 }
                    if n == 0 { continue }
                    let wb = page.selection(for: NSRange(location: i, length: n))?.bounds(for: page) ?? .zero
                    let x = Double(wb.minX - box.minX), maxX = Double(wb.maxX - box.minX)
                    if let c = current, x - c.maxX > max(main.0 * 1.5, 8) {
                        cells.append(Cell(text: c.text, x: c.x, maxX: c.maxX))
                        current = (String(word), x, maxX)
                    } else if let c = current {
                        current = (c.text + " " + word, c.x, max(c.maxX, maxX))
                    } else {
                        current = (String(word), x, maxX)
                    }
                }
                if let c = current { cells.append(Cell(text: c.text, x: c.x, maxX: c.maxX)) }
            }
            if cells.isEmpty {
                cells = [Cell(text: text, x: Double(b.minX - box.minX), maxX: Double(b.maxX - box.minX))]
            }
            lines.append(Line(text: text, size: main.0, bold: main.1, italic: main.2, thin: main.3,
                              x: Double(b.minX - box.minX), y: Double(box.maxY - b.maxY),
                              w: Double(b.width), h: Double(b.height), cells: cells, runs: runs))
        }
        pages.append(Page(w: Double(box.width), h: Double(box.height), lines: lines))
    }
    return pages
}

func render(_ doc: PDFDocument, _ jobs: [Job]) -> [String] {
    var done: [String] = []
    for j in jobs {
        guard let page = doc.page(at: j.page) else { continue }
        let box = page.bounds(for: .mediaBox)
        let width = Int((j.w * j.scale).rounded()), height = Int((j.h * j.scale).rounded())
        guard width > 0, height > 0,
              let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { continue }
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        ctx.scaleBy(x: j.scale, y: j.scale)
        ctx.translateBy(x: -j.x, y: -(Double(box.height) - j.y - j.h))
        page.draw(with: .mediaBox, to: ctx)
        guard let image = ctx.makeImage(),
              let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: j.out) as CFURL,
                                                         UTType.png.identifier as CFString, 1, nil) else { continue }
        CGImageDestinationAddImage(dest, image, nil)
        if CGImageDestinationFinalize(dest) { done.append(j.out) }
    }
    return done
}

let args = CommandLine.arguments
guard args.count == 3, let doc = PDFDocument(url: URL(fileURLWithPath: args[2])) else {
    FileHandle.standardError.write("usage: pdfkit-helper lines|render <file.pdf>\n".data(using: .utf8)!)
    exit(2)
}
let encoder = JSONEncoder()
switch args[1] {
case "lines":
    FileHandle.standardOutput.write(try! encoder.encode(readLines(doc)))
case "render":
    let jobs = (try? JSONDecoder().decode([Job].self, from: FileHandle.standardInput.readDataToEndOfFile())) ?? []
    FileHandle.standardOutput.write(try! encoder.encode(render(doc, jobs)))
default:
    exit(2)
}
