import Foundation
import ImageIO
import Vision
import AppKit
let args = CommandLine.arguments
if args.count != 4 { exit(2) }
let duration = Double(args[2])!, interval = Double(args[3])!
var output: [[String: Any]] = []
// Separate passes avoid Vision choosing Latin-only recognition for Korean captions.
let probe = VNRecognizeTextRequest()
probe.recognitionLevel = .accurate
probe.revision = VNRecognizeTextRequest.supportedRevisions.max() ?? probe.revision
func hasHangul(_ text: String) -> Bool {
    text.unicodeScalars.contains { (0xAC00...0xD7AF).contains($0.value) || (0x1100...0x11FF).contains($0.value) || (0x3130...0x318F).contains($0.value) }
}
func sameTextArea(_ a: CGRect, _ b: CGRect) -> Bool {
    let overlap = a.intersection(b)
    if overlap.isNull { return false }
    let smaller = min(a.width*a.height,b.width*b.height)
    return smaller > 0 && overlap.width*overlap.height/smaller > 0.45
}
do {
let supported = try probe.supportedRecognitionLanguages()
guard supported.contains("ko-KR"), supported.contains("en-US") else {
    throw NSError(domain:"ReferenceOCR",code:2,userInfo:[NSLocalizedDescriptionKey:"This macOS Vision revision does not support Korean and English OCR."])
}
for tick in 0..<Int(ceil(duration / interval)) {
    try autoreleasepool {
        let time = Double(tick) * interval
        let frameURL = URL(fileURLWithPath: args[1]).appendingPathComponent(String(format:"frame-%04d.jpg",tick+1))
        guard let src=CGImageSourceCreateWithURL(frameURL as CFURL,nil), let image=CGImageSourceCreateImageAtIndex(src,0,nil) else {throw NSError(domain:"ReferenceOCR",code:1)}
        var korean: [(VNRecognizedTextObservation,VNRecognizedText)] = []
        var english: [(VNRecognizedTextObservation,VNRecognizedText)] = []
        for languages in [["ko-KR", "en-US"], ["en-US", "ko-KR"]] {
            let request = VNRecognizeTextRequest()
            request.revision = probe.revision
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = false
            request.recognitionLanguages = languages
            try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
            for observation in request.results ?? [] {
                guard let candidate = observation.topCandidates(1).first else { continue }
                if languages[0] == "ko-KR" {
                    if hasHangul(candidate.string) && candidate.confidence >= 0.30 { korean.append((observation,candidate)) }
                } else if candidate.confidence >= 0.35 { english.append((observation,candidate)) }
            }
        }
        let selected = korean + english.filter { entry in
            !korean.contains { sameTextArea($0.0.boundingBox, entry.0.boundingBox) }
        }
        let bitmap = NSBitmapImageRep(cgImage: image)
        var texts: [[String: Any]] = []
        for (observation,candidate) in selected {
            let b = observation.boundingBox
            // Choose the lightest foreground quartile; this is a color estimate, not font identification.
            let x0 = max(0,Int(b.minX * Double(image.width))), x1 = min(image.width-1,Int(b.maxX * Double(image.width)))
            let y0 = max(0,Int((1-b.maxY) * Double(image.height))), y1 = min(image.height-1,Int((1-b.minY) * Double(image.height)))
            var colors: [(Double,Double,Double,Double)] = []
            if x1 >= x0 && y1 >= y0 {
                for y in stride(from:y0,through:y1,by:2) { for x in stride(from:x0,through:x1,by:2) {
                    if let c = bitmap.colorAt(x:x,y:y)?.usingColorSpace(.deviceRGB) { colors.append((c.redComponent+c.greenComponent+c.blueComponent,c.redComponent,c.greenComponent,c.blueComponent)) }
                }}
            }
            colors.sort { $0.0 > $1.0 }
            let chosen = Array(colors.prefix(max(1,colors.count/5)))
            var color = "#FFFFFF"
            if !chosen.isEmpty {
                var red=0.0, green=0.0, blue=0.0
                for value in chosen {red += value.1; green += value.2; blue += value.3}
                let divisor=Double(chosen.count)
                color=String(format:"#%02X%02X%02X",Int(red/divisor*255),Int(green/divisor*255),Int(blue/divisor*255))
            }
            texts.append(["text":candidate.string,"confidence":candidate.confidence,"x":b.minX,"y":1-b.maxY,"width":b.width,"height":b.height,"color":color])
        }
        output.append(["time":time,"width":image.width,"height":image.height,"texts":texts])
    }
}
let data = try JSONSerialization.data(withJSONObject:output)
FileHandle.standardOutput.write(data)
} catch {
    FileHandle.standardError.write(Data(("Local Vision OCR failed: \(error.localizedDescription)\n").utf8))
    exit(1)
}
