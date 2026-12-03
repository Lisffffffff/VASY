using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Validation;

using var input = new MemoryStream();
Console.OpenStandardInput().CopyTo(input);
input.Position = 0;
using var document = WordprocessingDocument.Open(input, false);
var issues = new OpenXmlValidator(FileFormatVersions.Office2019).Validate(document).Take(20).ToArray();
foreach (var issue in issues)
    Console.Error.WriteLine($"{issue.Part?.Uri} {issue.Path?.XPath}: {issue.Description}");
return issues.Length == 0 ? 0 : 1;
