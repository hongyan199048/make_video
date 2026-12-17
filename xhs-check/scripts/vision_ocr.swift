// macOS Vision OCR：输入 JSON 帧清单 [{path,time}]，按输入顺序每帧输出一行 JSON {time,lines:[{text,conf,box:[x,y,w,h]}]}。
// box 为归一化坐标，y 从画面顶部向下计。并发识别，输出顺序与输入一致。
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count >= 2, let data = try? Data(contentsOf: URL(fileURLWithPath: args[1])),
      let items = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] else {
    FileHandle.standardError.write("usage: vision_ocr <frames.json>\n".data(using: .utf8)!); exit(2)
}
let fast = args.count >= 3 && args[2] == "fast"
var results = [String](repeating: "", count: items.count)
let lock = NSLock()
DispatchQueue.concurrentPerform(iterations: items.count) { i in
    autoreleasepool {
        let item = items[i]
        var out: [String: Any] = ["time": item["time"] ?? 0, "path": item["path"] ?? ""]
        do {
            let handler = VNImageRequestHandler(url: URL(fileURLWithPath: item["path"] as! String), options: [:])
            let req = VNRecognizeTextRequest()
            req.recognitionLevel = fast ? .fast : .accurate
            req.recognitionLanguages = ["zh-Hans", "en-US"]
            req.usesLanguageCorrection = false
            try handler.perform([req])
            out["lines"] = (req.results ?? []).compactMap { o -> [String: Any]? in
                guard let c = o.topCandidates(1).first else { return nil }
                let b = o.boundingBox
                return ["text": c.string, "conf": c.confidence, "box": [b.minX, 1 - b.maxY, b.width, b.height]]
            }
        } catch { out["error"] = String(describing: error); out["lines"] = [] }
        let s = String(data: try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]), encoding: .utf8)!
        lock.lock(); results[i] = s; lock.unlock()
    }
}
for r in results { print(r) }
