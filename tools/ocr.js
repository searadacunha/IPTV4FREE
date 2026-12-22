// Prints the text written on each picture given, a form feed between two: macOS's own recognition, on this computer.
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
    return (ObjC.unwrap(request.results) || []).map(found => ObjC.unwrap(found.topCandidates(1).objectAtIndex(0).string)).join(' ')
  }).join('\f')
}
