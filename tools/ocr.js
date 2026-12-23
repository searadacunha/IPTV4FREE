// Prints the text written on each picture given, a form feed between two: macOS's own recognition, on this computer.
// One line per text found: "x y<TAB>text", x and y its middle in hundredths of the picture (0 0 is the top left).
//   osascript -l JavaScript tools/ocr.js PICTURE...
ObjC.import('Foundation')
ObjC.import('Vision')

function run(paths) {
  return paths.map(path => {
    const request = $.VNRecognizeTextRequest.alloc.init
    request.recognitionLevel = 0 // accurate
    request.usesLanguageCorrection = false
    $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(path), $.NSDictionary.dictionary)
      .performRequestsError($.NSArray.arrayWithObject(request), null)
    return (ObjC.unwrap(request.results) || []).map(found => {
      const b = found.boundingBox
      const at = [b.origin.x + b.size.width / 2, 1 - b.origin.y - b.size.height / 2].map(v => Math.round(v * 100)).join(' ')
      return at + '\t' + ObjC.unwrap(found.topCandidates(1).objectAtIndex(0).string)
    }).join('\n')
  }).join('\f')
}
