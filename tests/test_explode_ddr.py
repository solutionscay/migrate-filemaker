import contextlib
import glob
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import explode_ddr  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "mini_ddr.xml")
TWO_FILE = os.path.join(HERE, "fixtures", "two_file")

# Synthetic DDR, one element per class of gap the exploder once had. No client data.
GAPS = """<?xml version="1.0" encoding="UTF-16"?>
<FMPReport type="Report" version="22.0.6">
<File name="Gaps.fmp12" path="host">
  <BaseTableCatalog>
    <BaseTable id="1" name="Shadow" records="42" shadow="True" comment="ESS copy">
      <DataSourceRef name="SQL" catalogName="db" schemaName="dbo" tableName="T"/>
      <FieldCatalog>
        <Field id="1" dataType="Text" fieldType="Normal" name="code">
          <AutoEnter allowEditing="True" calculation="False" constant="False" lookup="False">
            <ConstantData/>
            <Calculation table="Shadow">"old rule"</Calculation>
          </AutoEnter>
        </Field>
      </FieldCatalog>
    </BaseTable>
  </BaseTableCatalog>
  <RelationshipGraph>
    <TableList><Table id="100" baseTableId="1" baseTable="Shadow" name="Shadow"/></TableList>
    <RelationshipList/>
  </RelationshipGraph>
  <LayoutCatalog>
    <Layout id="5" name="Form">
      <Table id="100" name="Shadow"/>
      <Object type="Field" key="1" flags="0">
        <FieldObj numOfReps="1" displayType="3" flags="0">
          <Name>Shadow::code</Name>
          <ValueList>Codes</ValueList>
          <ExtendedAttributes fontHeight="10" graphicFormat="5">
            <NumFormat flags="2574" charStyle="0" currencySymbol="€" decimalDigits="2" trueString="Yes" falseString="No"/>
          </ExtendedAttributes>
          <DDRInfo>
            <Field name="code" id="1" repetition="2" maxRepetition="3" table="Shadow"/>
            <ValueList name="Codes" id="7"/>
          </DDRInfo>
        </FieldObj>
      </Object>
      <Object type="Text" key="2" flags="0">
        <TextObj flags="2"><CharacterStyleVector><Style><Data>line one\rline two</Data></Style></CharacterStyleVector></TextObj>
      </Object>
      <Object type="Button" key="3" flags="0">
        <ButtonObj buttonFlags="0">
          <Step enable="True" id="1" name="Perform Script"><StepText>Perform Script [ "Gone" ]</StepText><Script id="77" name="Gone"/></Step>
        </ButtonObj>
      </Object>
    </Layout>
  </LayoutCatalog>
  <ScriptCatalog>
    <Script id="9" name="Mail" runFullAccess="True" includeInMenu="False">
      <StepList>
        <Step enable="True" id="87" name="Show Custom Dialog">
          <StepText>Show Custom Dialog [ "Pick" ]</StepText>
          <Buttons>
            <Button CommitState="True"><Calculation>"Save"</Calculation></Button>
            <Button CommitState="False"><Calculation>"Discard"</Calculation></Button>
          </Buttons>
        </Step>
        <Step enable="True" id="74" name="Go to Related Record">
          <StepText>Go to Related Record [ From table: "Shadow"; New window ]</StepText>
          <Name><Calculation>"Detail window"</Calculation></Name>
        </Step>
        <Step enable="True" id="63" name="Send Mail">
          <StepText>Send Mail [ Send via SMTP Server; User Name: "mailer"; Password: "s3cretPa55" ]</StepText>
          <SMTPUserName><Calculation>"mailer"</Calculation></SMTPUserName>
          <SMTPPassword><Calculation>"s3cretPa55"</Calculation></SMTPPassword>
        </Step>
        <Step enable="True" id="141" name="Set Variable">
          <StepText>Set Variable [ $sig; Value: MBS ( "Hash.HMAC" ; "SHA256" ; "wJalrXUtnFEMI7K7MDENG9bPxRfiCYEXAMPLEKEY" ; $d ) ]</StepText>
          <Value><Calculation>MBS ( "Hash.HMAC" ; "SHA256" ; "wJalrXUtnFEMI7K7MDENG9bPxRfiCYEXAMPLEKEY" ; $d )</Calculation>
            <DisplayCalculation><Chunk type="FunctionRef">// sign it, then send //</Chunk><Chunk type="FunctionRef">MBS</Chunk></DisplayCalculation></Value>
          <Name>$sig</Name>
        </Step>
        <Step enable="True" id="141" name="Set Variable">
          <StepText>Set Variable [ $id; Value: JSONGetElement ( $r ; "access_token" ) ]</StepText>
          <Value><Calculation>JSONGetElement ( $r ; "access_token" )</Calculation></Value>
          <Name>$id</Name>
        </Step>
      </StepList>
    </Script>
  </ScriptCatalog>
  <AuthFileCatalog requireAuthorization="True"/>
  <ExternalDataSourcesCatalog>
    <OdbcDataSource id="2" name="SQL" DSN="SQL">
      <Username><Calculation>"dbuser"</Calculation></Username>
      <Password><Calculation>"Odbc-pw-123"</Calculation></Password>
    </OdbcDataSource>
  </ExternalDataSourcesCatalog>
</File>
</FMPReport>
"""


# A date format whose separator code is a lone UTF-16 surrogate (0xDB50), as FileMaker
# writes in the wild. Once crashed the strict UTF-8 write of the layout file (issue #12).
SURROGATE = """<?xml version="1.0" encoding="UTF-16"?>
<FMPReport type="Report" version="22.0.6">
<File name="Repro.fmp12" path="host">
  <BaseTableCatalog>
    <BaseTable id="1" name="T"><FieldCatalog>
      <Field id="1" dataType="Date" fieldType="Normal" name="d"/>
    </FieldCatalog></BaseTable>
  </BaseTableCatalog>
  <RelationshipGraph>
    <TableList><Table id="100" baseTableId="1" baseTable="T" name="T"/></TableList>
    <RelationshipList/>
  </RelationshipGraph>
  <LayoutCatalog>
    <Layout id="5" name="Form">
      <Table id="100" name="T"/>
      <Object type="Field" key="1" flags="0">
        <FieldObj numOfReps="1" displayType="0" flags="0">
          <Name>T::d</Name>
          <ExtendedAttributes fontHeight="10" graphicFormat="0">
            <DateFormat format="168" charStyle="0" monthStyle="231" dayStyle="11" separator="56144">
              <DateElement>0</DateElement>
              <DateElementSep index="0"></DateElementSep>
            </DateFormat>
          </ExtendedAttributes>
          <DDRInfo><Field name="d" id="1" repetition="1" maxRepetition="1" table="T"/></DDRInfo>
        </FieldObj>
      </Object>
    </Layout>
  </LayoutCatalog>
</File>
</FMPReport>
"""


# Items has an inactive lookup that names Orders field 6, and no field 6 of its own.
NESTED_FIELD = """<?xml version="1.0" encoding="UTF-16"?>
<FMPReport type="Report" version="22.0.6">
<File name="Nested.fmp12" path="host">
  <BaseTableCatalog>
    <BaseTable id="1" name="Orders"><FieldCatalog>
      <Field id="1" dataType="Text" fieldType="Normal" name="code"/>
      <Field id="6" dataType="Text" fieldType="Normal" name="note"/>
    </FieldCatalog></BaseTable>
    <BaseTable id="2" name="Items"><FieldCatalog>
      <Field id="1" dataType="Text" fieldType="Normal" name="sku">
        <AutoEnter allowEditing="True" lookup="False">
          <Lookup><Field table="Orders" id="6" name="note"/></Lookup>
        </AutoEnter>
      </Field>
    </FieldCatalog></BaseTable>
    <BaseTable id="3" name="OldForm">
      <Field id="4" dataType="Text" fieldType="Normal" name="kept"/>
    </BaseTable>
  </BaseTableCatalog>
  <RelationshipGraph>
    <TableList>
      <Table id="100" baseTableId="1" baseTable="Orders" name="Orders"/>
      <Table id="101" baseTableId="2" baseTable="Items" name="Items"/>
      <Table id="102" baseTableId="3" baseTable="OldForm" name="OldForm"/>
    </TableList>
    <RelationshipList/>
  </RelationshipGraph>
  <ScriptCatalog>
    <Script id="9" name="Check">
      <StepList>
        <Step enable="True" id="76" name="Set Field">
          <StepText>Set Field [ Items::&lt;Field Missing&gt; ]</StepText>
          <Field table="Items" id="6" name=""/>
        </Step>
        <Step enable="True" id="76" name="Set Field">
          <StepText>Set Field [ Items::sku ]</StepText>
          <Field table="Items" id="1" name="sku"/>
        </Step>
        <Step enable="True" id="76" name="Set Field">
          <StepText>Set Field [ OldForm::kept ]</StepText>
          <Field table="OldForm" id="4" name="kept"/>
        </Step>
      </StepList>
    </Script>
  </ScriptCatalog>
</File>
</FMPReport>
"""


# FileMaker's own markers for a deleted target, in each place they can sit. No client data.
MARKERS = """<?xml version="1.0" encoding="UTF-16"?>
<FMPReport type="Report" version="22.0.6">
<File name="Marks.fmp12" path="host">
  <BaseTableCatalog>
    <BaseTable id="1" name="Orders"><FieldCatalog>
      <Field id="1" dataType="Text" fieldType="Normal" name="code"/>
    </FieldCatalog></BaseTable>
  </BaseTableCatalog>
  <RelationshipGraph>
    <TableList><Table id="100" baseTableId="1" baseTable="Orders" name="Orders"/></TableList>
    <RelationshipList/>
  </RelationshipGraph>
  <LayoutCatalog>
    <Layout id="1" name="Live">
      <Object type="Field" key="1" flags="0">
        <ConditionalFormatting><Item><Condition>
          <Calculation>Check ( Orders::&lt;Field Missing&gt; )</Calculation>
          <DisplayCalculation><Chunk type="NoRef">Check ( Orders::&lt;Field Missing&gt; )</Chunk></DisplayCalculation>
        </Condition></Item></ConditionalFormatting>
      </Object>
    </Layout>
    <Layout id="2" name="Commented">
      <Object type="Field" key="1" flags="0">
        <ConditionalFormatting><Item><Condition>
          <Calculation>/*Check ( Orders::&lt;Field Missing&gt; )*/ 1 // &lt;Table Missing&gt;</Calculation>
        </Condition></Item></ConditionalFormatting>
      </Object>
    </Layout>
    <Layout id="3" name="Literal">
      <Object type="Field" key="1" flags="0">
        <ConditionalFormatting><Item><Condition>
          <Calculation>"say \\" &lt;unknown&gt; \\" // &lt;Field Missing&gt;" = "&lt;Field Missing&gt;"</Calculation>
        </Condition></Item></ConditionalFormatting>
      </Object>
    </Layout>
    <Layout id="5" name="Button">
      <Object type="Button" key="1" flags="0">
        <ButtonObj buttonFlags="0">
          <Step enable="True" id="6" name="Go to Layout"><StepText>Go to Layout [ &lt;unknown&gt; ]</StepText><Layout id="0" name=""/></Step>
          <Step enable="True" id="99" name="Some Step"><StepText>Some Step [ &lt;File Missing&gt; ]</StepText></Step>
        </ButtonObj>
      </Object>
    </Layout>
    <Layout id="4" name="Merge">
      <Object type="Text" key="1" flags="0">
        <TextObj flags="0">
          <ParagraphStyleVector><Style><Data>&lt;&lt;Orders::&lt;Field Missing&gt;&gt;&gt;</Data></Style></ParagraphStyleVector>
          <CharacterStyleVector><Style><Data>&lt;&lt;Orders::&lt;Field Missing&gt;&gt;&gt;</Data></Style></CharacterStyleVector>
        </TextObj>
      </Object>
    </Layout>
  </LayoutCatalog>
  <ScriptCatalog>
    <Script id="1" name="ById"><StepList>
      <Step enable="True" id="76" name="Set Field">
        <StepText>Set Field [ Orders::&lt;Field Missing&gt; ]</StepText>
        <Field table="Orders" id="6" name=""/>
      </Step>
      <Step enable="False" id="6" name="Go to Layout">
        <StepText>// Go to Layout [ &lt;unknown&gt; ]</StepText>
        <Layout id="0" name=""/>
      </Step>
    </StepList></Script>
    <Script id="2" name="InCalc"><StepList>
      <Step enable="True" id="141" name="Set Variable">
        <StepText>Set Variable [ $x; Value: &lt;Function Missing&gt; ( 1 ) ]</StepText>
        <Value><Calculation>&lt;Function Missing&gt; ( 1 )</Calculation></Value>
        <Name>$x</Name>
      </Step>
    </StepList></Script>
    <Script id="3" name="TextOnly"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step [ &lt;File Missing&gt; ]</StepText>
      </Step>
    </StepList></Script>
    <Script id="6" name="EmptySlot"><StepList>
      <Step enable="True" id="76" name="Set Field">
        <StepText>Set Field [ &lt;Table Missing&gt;; "" ]</StepText>
        <Field table="" id="0" name=""/>
      </Step>
    </StepList></Script>
    <Script id="8" name="OtherKind"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step [ Orders::&lt;Field Missing&gt; ]</StepText>
        <Layout id="55" name=""/>
      </Step>
    </StepList></Script>
    <Script id="10" name="ZeroLayout"><StepList>
      <Step enable="True" id="6" name="Go to Layout">
        <StepText>Go to Layout [ &lt;unknown&gt; ]</StepText>
        <Layout id="0" name=""/>
      </Step>
    </StepList></Script>
    <Script id="11" name="Mixed"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step [ &lt;unknown&gt;; Orders::&lt;Field Missing&gt;; &lt;File Missing&gt; ]</StepText>
        <Field table="Orders" id="6" name=""/>
      </Step>
    </StepList></Script>
    <Script id="12" name="GoneOccurrence"><StepList>
      <Step enable="True" id="76" name="Set Field">
        <StepText>Set Field [ &lt;Table Missing&gt;; "" ]</StepText>
        <Field table="GoneTO" id="3" name=""/>
      </Step>
    </StepList></Script>
    <Script id="13" name="CalcAndId"><StepList>
      <Step enable="True" id="76" name="Set Field">
        <StepText>Set Field [ Orders::&lt;Field Missing&gt;; &lt;Field Missing&gt; + &lt;Table Missing&gt; ]</StepText>
        <Field table="Orders" id="6" name=""/>
        <Calculation>&lt;Field Missing&gt; + &lt;Table Missing&gt;</Calculation>
      </Step>
    </StepList></Script>
    <Script id="4" name="NotReferences"><StepList>
      <Step enable="True" id="89" name="# (comment)">
        <StepText># the &lt;Field Missing&gt; text</StepText>
        <Text># the &lt;Field Missing&gt; text</Text>
      </Step>
      <Step enable="True" id="61" name="Insert Text">
        <StepText>Insert Text [ "payload" ]</StepText>
        <Text>&lt;Field Missing&gt; as plain data</Text>
      </Step>
    </StepList></Script>
    <Script id="5" name="ByName"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step</StepText>
        <FieldReference><TableOccurrenceReference id="-1" name="&lt;Table Missing&gt;"/></FieldReference>
      </Step>
    </StepList></Script>
  </ScriptCatalog>
  <CustomFunctionCatalog>
    <CustomFunction id="7" name="Fn"><Calculation>&lt;Table Missing&gt;::x</Calculation></CustomFunction>
  </CustomFunctionCatalog>
</File>
</FMPReport>
"""


# One reference per class that was checked poorly or printed ref=missing with no row.
CHECKS = """<?xml version="1.0" encoding="UTF-16"?>
<FMPReport type="Report" version="22.0.6">
<File name="Checks.fmp12" path="host">
  <BaseTableCatalog>
    <BaseTable id="1" name="Orders"><FieldCatalog>
      <Field id="1" dataType="Text" fieldType="Normal" name="code"/>
    </FieldCatalog></BaseTable>
    <BaseTable id="2" name="Linked">
      <DataSourceRef name="GoneSource" catalogName="c" schemaName="s" tableName="t"/>
      <FieldCatalog><Field id="1" dataType="Text" fieldType="Normal" name="x"/></FieldCatalog>
    </BaseTable>
  </BaseTableCatalog>
  <RelationshipGraph>
    <TableList>
      <Table id="100" baseTableId="1" baseTable="Orders" name="Orders"/>
      <Table id="101" baseTableId="77" baseTable="GoneBase" name="NoBase"/>
    </TableList>
    <RelationshipList>
      <Relationship id="5">
        <LeftTable name="Orders"/>
        <RightTable name="GoneTO"/>
      </Relationship>
    </RelationshipList>
  </RelationshipGraph>
  <ScriptCatalog>
    <Script id="1" name="Good"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step</StepText>
        <FieldList>
          <FieldReference id="1" name="code"><TableOccurrenceReference id="100" name="Orders"/></FieldReference>
        </FieldList>
      </Step>
    </StepList></Script>
    <Script id="2" name="GoneField"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step</StepText>
        <FieldList>
          <FieldReference id="44" name="old"><TableOccurrenceReference id="100" name="Orders"/></FieldReference>
        </FieldList>
      </Step>
    </StepList></Script>
    <Script id="3" name="GoneOccurrence"><StepList>
      <Step enable="True" id="99" name="Some Step">
        <StepText>Some Step</StepText>
        <FieldList>
          <FieldReference id="1" name="code"><TableOccurrenceReference id="555" name="GoneTO"/></FieldReference>
        </FieldList>
      </Step>
    </StepList></Script>
  </ScriptCatalog>
</File>
</FMPReport>
"""


def explode(paths, out):
    ex = explode_ddr.Exploder(out)
    with contextlib.redirect_stdout(io.StringIO()):
        results = list(ex.explode(paths))
        ex.write_index()
    return ex, results


def read_all(out):
    texts = {}
    for path in glob.glob(os.path.join(out, "**", "*.txt"), recursive=True):
        with open(path, encoding="utf-8") as fh:
            texts[os.path.relpath(path, out)] = fh.read()
    return texts


class FixtureTest(unittest.TestCase):
    """The shipped fixtures pass every coverage gate, and the index lists every file."""

    def test_fixture_passes_every_gate(self):
        with tempfile.TemporaryDirectory() as out:
            ex, results = explode([FIXTURE], out)
            for _src, raw, shown, uncovered in results:
                self.assertEqual(raw, shown)
                self.assertEqual(uncovered, [])
            self.assertEqual(ex.bad_lines, [])
            with open(os.path.join(out, "index.tsv"), encoding="utf-8") as fh:
                rows = fh.read().splitlines()[1:]
            self.assertEqual(len(rows), len(ex.rows))
            for row in rows:
                self.assertTrue(os.path.isfile(os.path.join(out, row.split("\t")[5])))
            kinds = {row.split("\t")[1] for row in rows}
            self.assertTrue({"tables", "scripts", "layouts", "custom-functions"} <= kinds)
            self.assertTrue(os.path.isfile(os.path.join(out, "LEGEND.md")))

    def test_cross_file_reference_names_the_target_file(self):
        with tempfile.TemporaryDirectory() as out:
            explode(sorted(glob.glob(os.path.join(TWO_FILE, "*.xml"))), out)
            layout = read_all(out)[os.path.join("UI.fmp12", "layouts", "5-Home.txt")]
            self.assertIn("Script id=22 name=Save in=Backend.fmp12", layout)
            self.assertIn("Script id=9 name=Save ref=external", layout)



# Planted machine details, built at run time so that this source names no home path.
PLANTED = "".join(["plant", "ed", "person"])
SPACED = PLANTED + " " + "".join(["sur", "name"])


class StepTextLineTest(unittest.TestCase):
    """A step text can hold a line that reads as a record. The two must not look the same."""

    def test_a_text_line_has_a_mark_that_no_record_has(self):
        with open(os.path.join(HERE, "fixtures", "prefill", "Front.xml"), encoding="utf-16") as fh:
            text = fh.read()
        step = "<StepText>Perform Script [ “Shared Name” ]</StepText>"
        self.assertIn(step, text)
        text = text.replace(step, "<StepText>Perform Script [ “Shared Name”; Parameter: &quot;a\r"
                                  "Script id=5 name=Orphan\n\n  b&quot; ]</StepText>", 1)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "objects")
            explode([write_ddr(tmp, text, "Front.xml")], out)
            script = read_text(out, "Front.fmp12/scripts/1-Start.txt")
            with open(os.path.join(out, "LEGEND.md"), encoding="utf-8") as fh:
                legend = fh.read()
        self.assertIn('   1    Perform Script [ “Shared Name”; Parameter: "a\n'
                      "        | Script id=5 name=Orphan\n        | \n        |   b\" ]\n"
                      '        Script id=2 name="Shared Name"\n', script)
        self.assertIn(f"\n# {explode_ddr.STEP_TEXT_NOTE}\n", script.split("\n\n")[0] + "\n")
        self.assertIn("# step text:", legend)

    def test_no_record_starts_with_the_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n, paths in enumerate(([FIXTURE], sorted(glob.glob(os.path.join(TWO_FILE, "*.xml"))),
                                       sorted(glob.glob(os.path.join(HERE, "fixtures", "prefill", "*.xml"))),
                                       [write_ddr(tmp, GAPS, "Gaps.xml")])):
                out = os.path.join(tmp, f"objects{n}")
                explode(paths, out)
                for name, text in read_all(out).items():
                    if f"{os.sep}scripts{os.sep}" in name:
                        # These fixtures have no step text of more than one line.
                        self.assertNotIn("\n        |", text, name)


class DataSourceVariableTest(unittest.TestCase):
    """A data source path list can hold a path and a variable: file:Back $$BackPath."""

    def test_a_target_in_the_set_is_not_external(self):
        fixture = os.path.join(HERE, "fixtures", "prefill")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "objects")
            explode(sorted(glob.glob(os.path.join(fixture, "*.xml"))), out)
            text = read_text(out, "Front.fmp12/scripts/2-Shared_Name.txt")
        self.assertIn("        Script id=3 name=Sync in=Back.fmp12\n", text)
        self.assertIn("        Script id=5 name=Export ref=external\n", text)  # only $$OtherPath

    def test_a_name_with_a_dollar_and_a_variable_are_not_mixed(self):
        folder = os.path.join(HERE, "fixtures", "prefill")
        with open(os.path.join(folder, "Front.xml"), encoding="utf-16") as fh:
            front = fh.read()
        with open(os.path.join(folder, "Back.xml"), encoding="utf-16") as fh:
            back = fh.read()
        for paths, files, expected in (
            ("file:Back $Archive.fmp12", ["Back", "Back $Archive"], "in=Back_Archive.fmp12"),
            ("file:Back $Archive.fmp12", ["Back"], "ref=external"),
            ("file:Back $$Old", ["Back", "Back $$Old"], "in=Back_Old.fmp12"),
            ("file:Back $$Old $$BackPath", ["Back", "Back $$Old"], "in=Back_Old.fmp12"),
            ("file:Back $$Old $$BackPath", ["Back $$Old"], "in=Back_Old.fmp12"),
            ("file:Absent $$BackPath", ["$$BackPath"], "ref=external"),
            ("file:Back $$BackPath", ["Back", "$$BackPath"], "in=Back.fmp12"),
            ("file:Back&#10;$$Old", ["Back", "Back $$Old"], "in=Back.fmp12"),
            ("file:$Archive Copy.fmp12", ["$Archive Copy"], "in=Archive_Copy.fmp12"),
            ("$$BackPath file:Back", ["$$BackPath", "Back"], "in=Back.fmp12"),
        ):
            with self.subTest(paths=paths, files=files), tempfile.TemporaryDirectory() as tmp:
                self.assertIn('pathList="file:Back $$BackPath"', front)
                ddr = [write_ddr(tmp, front.replace('"file:Back $$BackPath"', f'"{paths}"'), "Front.xml")]
                ddr += [write_ddr(tmp, back.replace('name="Back.fmp12"', f'name="{name}.fmp12"'), f"{n}.xml")
                        for n, name in enumerate(files)]
                explode(ddr, os.path.join(tmp, "objects"))
                text = read_text(os.path.join(tmp, "objects"), "Front.fmp12/scripts/2-Shared_Name.txt")
                self.assertIn(f"        Script id=3 name=Sync {expected}\n", text)


def posix(*parts):
    return "/" + "/".join(parts)


def windows(*parts):
    return "\\".join(parts)


def fixture_text():
    """The mini fixture with a file options element, which it does not carry itself."""
    with open(FIXTURE, encoding="utf-16") as fh:
        text = fh.read()
    assert text.count("</File>") == 1, "fixture changed; </File> is gone"
    return text.replace("</File>", '<Options><OnOpen><Account name="fixture_account" />'
                                   '</OnOpen></Options>\n</File>')


def write_ddr(folder, text, name="Mini.xml"):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-16") as fh:
        fh.write(text)
    return os.path.join(folder, name)


def index_rows(out):
    with open(os.path.join(out, "index.tsv"), encoding="utf-8") as fh:
        return [line.split("\t") for line in fh.read().splitlines()[1:]]


def read_text(out, name):
    with open(os.path.join(out, name), encoding="utf-8") as fh:
        return fh.read()


class HostLineTest(unittest.TestCase):
    """`# host:` holds the FileMaker file name, whatever the DDR's File path is."""

    def host_line(self, path_attr):
        text = fixture_text()
        old = 'path="mini.example.test"'
        self.assertIn(old, text, "fixture changed; File path attribute is gone")
        text = text.replace(old, "" if path_attr is None else f'path="{path_attr}"')
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            explode([write_ddr(os.path.join(tmp, "raw"), text)], out)
            options = read_text(out, os.path.join("Mini.fmp12", "file", "0-options.txt"))
        return [line for line in options.splitlines() if line.startswith("# host:")]

    def test_every_path_form_gives_the_file_name(self):
        for path_attr in (posix("Volumes", "Macintosh HD", "Users", PLANTED, "dir") + "/",
                          "fm.example.test",
                          windows("C:", "Users", SPACED, "dir") + "\\",
                          "",
                          None):
            with self.subTest(path_attr=path_attr):
                self.assertEqual(self.host_line(path_attr), ["# host: Mini.fmp12"])


class HomeRedactionTest(unittest.TestCase):
    """A home folder name in a copied FileMaker path becomes <user> in every output file,
    before hashing, and resolution does not change."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        text = fixture_text()
        mac = "filemac:" + posix("Macintosh HD", "Users", PLANTED, "Documents", "Inventory_Data.fmp12")
        win = "filewin:" + posix("C:", "Users", SPACED, "Docs", "Inventory_Data.fmp12")
        old_ds = 'pathList="file:Inventory_Data"'
        old_step = '<Step enable="True" id="92" name="Set Field">'
        assert old_ds in text and old_step in text, "fixture changed; injection points are gone"
        text = text.replace(old_ds, f'pathList="file:Inventory_Data {mac} {win}"')
        export = windows("C:", "Users", SPACED, "Desktop", "stock.csv")
        linux = posix("home", PLANTED, "exports", "stock.csv")
        done = posix("Users", "&lt;user&gt;", "kept.csv")
        other = posix("srv", "data", "stock.csv")
        steps = "".join(
            f'<Step enable="True" id="{9 + n}0{n}" name="Comment"><StepText># {value}</StepText></Step>'
            for n, value in enumerate((export, linux, done, other), 1))
        text = text.replace(old_step, steps + old_step)
        text = text.replace('path="mini.example.test"',
                            'path="' + posix("Volumes", "Macintosh HD", "Users", PLANTED, "Shared DB") + '/"')
        cls.plain = os.path.join(cls.tmp.name, "plain")
        cls.out = os.path.join(cls.tmp.name, "out")
        cls.plain_ex, _ = explode([write_ddr(os.path.join(cls.tmp.name, "plain_raw"), fixture_text())],
                                  cls.plain)
        cls.ex, cls.results = explode([write_ddr(os.path.join(cls.tmp.name, "raw"), text)], cls.out)
        cls.files = read_all(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_gates_pass(self):
        for _src, raw, shown, uncovered in self.results:
            self.assertEqual(raw, shown)
            self.assertEqual(uncovered, [])

    def test_no_home_folder_name_survives_in_any_output(self):
        for root, _dirs, names in os.walk(self.out):
            for name in names:
                path = os.path.join(root, name)
                self.assertNotIn(PLANTED.lower(), path.lower())
                self.assertNotIn(PLANTED.lower(), read_text(root, name).lower(), path)

    def test_paths_keep_their_root_and_the_rest(self):
        joined = "\n".join(self.files.values())
        self.assertIn("filemac:" + posix("Macintosh HD", "Users", "<user>", "Documents",
                                         "Inventory_Data.fmp12"), joined)
        self.assertIn("filewin:" + posix("C:", "Users", "<user>", "Docs", "Inventory_Data.fmp12"), joined)
        self.assertIn(windows("C:", "Users", "<user>", "Desktop", "stock.csv"), joined)
        self.assertIn(posix("home", "<user>", "exports", "stock.csv"), joined)
        self.assertIn(posix("Users", "<user>", "kept.csv"), joined)
        self.assertIn(posix("srv", "data", "stock.csv"), joined)

    def test_hashes_and_line_counts_are_those_of_the_written_files(self):
        import hashlib
        for row in index_rows(self.out):
            with open(os.path.join(self.out, row[5]), "rb") as fh:
                data = fh.read()
            self.assertEqual(row[6], hashlib.sha256(data).hexdigest(), row[5])
            self.assertEqual(int(row[7]), data.count(b"\n"), row[5])

    def test_resolution_and_unresolved_rows_do_not_change(self):
        self.assertEqual(read_text(self.out, "unresolved.tsv"), read_text(self.plain, "unresolved.tsv"))
        self.assertEqual([r[5] for r in index_rows(self.out)], [r[5] for r in index_rows(self.plain)])

    def test_legend_documents_the_marker_and_the_host_line(self):
        legend = read_text(self.out, "LEGEND.md")
        self.assertIn("`<user>` in a path replaces the name of a home folder", legend)
        self.assertIn("`# host:` in `file/0-options.txt` is the FileMaker file name", legend)

    def test_redact_leaves_other_text_alone(self):
        for value in ("Users and homes", posix("Users", "Shared", "x"), posix("Users", "<user>", "x"),
                      "fmnet:/192.0.2.4/Data", "Get ( AccountName )"):
            with self.subTest(value=value):
                self.assertEqual(explode_ddr.redact(value), value)
        self.assertEqual(explode_ddr.redact(posix("Users", PLANTED)), posix("Users", "<user>"))
        self.assertEqual(explode_ddr.redact("file%3A%2FUsers%2F" + PLANTED + "%2Fx"),
                         "file%3A%2FUsers%2F<user>%2Fx")

class GapTest(unittest.TestCase):
    """Each class of gap the real-DDR hunt found, on a synthetic DDR."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        raw = os.path.join(cls.tmp.name, "Gaps.xml")
        with open(raw, "w", encoding="utf-16") as fh:
            fh.write(GAPS)
        cls.out = os.path.join(cls.tmp.name, "out")
        cls.ex, cls.results = explode([raw], cls.out)
        cls.files = read_all(cls.out)
        cls.all = "\n".join(cls.files.values())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def file(self, kind, prefix):
        return next(t for p, t in self.files.items() if f"{os.sep}{kind}{os.sep}{prefix}" in p)

    def test_gates_pass(self):
        for _src, raw, shown, uncovered in self.results:
            self.assertEqual(raw, shown)
            self.assertEqual(uncovered, [])
        self.assertEqual(self.ex.bad_lines, [])

    def test_layout_field_has_id_repetition_and_value_list_id(self):
        layout = self.file("layouts", "5-")
        self.assertIn("Field: Shadow::code#1 rep=2/3", layout)
        self.assertIn("ValueList: Codes#7", layout)

    def test_display_format_and_decoded_code(self):
        layout = self.file("layouts", "5-")
        self.assertIn("displayType=3(checkbox-set)", layout)
        self.assertIn("Display: number flags=2574", layout)
        self.assertIn("currencySymbol=€", layout)
        with open(os.path.join(self.out, "LEGEND.md"), encoding="utf-8") as fh:
            legend = fh.read()
        self.assertIn("### FieldObj@displayType", legend)
        self.assertIn("- `2574`: unknown (1)", legend)

    def test_carriage_return_becomes_a_line(self):
        self.assertNotIn("\r", self.all)
        layout = self.file("layouts", "5-")
        self.assertIn("  | line one\n", layout)

    def test_dangling_reference_is_marked_and_listed(self):
        self.assertIn("Script id=77 name=Gone ref=missing", self.file("layouts", "5-"))
        with open(os.path.join(self.out, "unresolved.tsv"), encoding="utf-8") as fh:
            self.assertIn("Script\t77\tGone\tmissing", fh.read())

    def test_script_options_dialog_buttons_and_omitted_calculations(self):
        script = self.file("scripts", "9-")
        self.assertIn("# options: runFullAccess=True includeInMenu=False", script)
        self.assertIn('Button 1 CommitState=True: "Save"', script)
        self.assertIn('Button 2 CommitState=False: "Discard"', script)
        self.assertIn('| "Detail window"', script)  # GTRR window name, not in StepText

    def test_comment_chunk_is_not_a_function_ref(self):
        script = self.file("scripts", "9-")
        self.assertNotIn("fn://", script)

    def test_base_table_attributes(self):
        table = self.file("tables", "1-")
        self.assertIn("# records: 42", table)
        self.assertIn("# comment: ESS copy", table)
        self.assertIn("# shadow: True", table)
        self.assertIn("table db.dbo.T", table)

    def test_inactive_auto_enter_is_marked(self):
        table = self.file("tables", "1-")
        self.assertIn("calculation=False", table)
        self.assertIn("(inactive):", table)
        self.assertNotIn("constant=False", table)  # its ConstantData is empty: nothing inactive

    def test_values_are_written_as_the_ddr_has_them(self):
        script = self.file("scripts", "9-")
        self.assertIn('Password: "s3cretPa55"', script)
        self.assertIn('"wJalrXUtnFEMI7K7MDENG9bPxRfiCYEXAMPLEKEY"', script)
        self.assertIn('"mailer"', script)
        self.assertIn('"access_token"', script)
        source = self.file("data-sources", "2-")
        self.assertIn('"Odbc-pw-123"', source)
        self.assertIn('"dbuser"', source)

    def test_catalog_attributes_have_a_file(self):
        self.assertIn("requireAuthorization=True", self.file("auth-files", "catalog-"))

    def test_census_reports_an_unread_class(self):
        raw = os.path.join(self.tmp.name, "extra", "Gaps.xml")
        os.makedirs(os.path.dirname(raw))
        with open(raw, "w", encoding="utf-16") as fh:
            fh.write(GAPS.replace('<ValueList name="Codes" id="7"/>',
                                  '<ValueList name="Codes" id="7"/><Mystery code="1"/>'))
        _ex, results = explode([raw], os.path.join(self.tmp.name, "extra", "out"))
        self.assertIn("DDRInfo/Mystery", results[0][3])


class CliTest(unittest.TestCase):
    """The command line run exits 0 and writes every value as the DDR has it."""

    def test_run_exits_zero_with_values_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "raw")
            os.makedirs(raw)
            with open(os.path.join(raw, "Gaps.xml"), "w", encoding="utf-16") as fh:
                fh.write(GAPS)
            out = os.path.join(tmp, "out")
            run = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "explode_ddr.py"), raw, out],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertNotIn("ERROR", run.stderr)
            self.assertEqual(sorted(f for f in os.listdir(out) if not os.path.isdir(os.path.join(out, f))),
                             ["LEGEND.md", "index.tsv", "unresolved.tsv"])
            self.assertIn("s3cretPa55", "\n".join(read_all(out).values()))
            self.assertIn("markers in commented-out code, skipped: 0", run.stdout)

    def test_run_prints_how_many_commented_markers_it_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "raw")
            os.makedirs(raw)
            with open(os.path.join(raw, "Marks.xml"), "w", encoding="utf-16") as fh:
                fh.write(MARKERS)
            run = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "explode_ddr.py"),
                                  raw, os.path.join(tmp, "out")], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("markers in commented-out code, skipped: 2", run.stdout)


class SeparatorCodeTest(unittest.TestCase):
    """A separator code that is no character shows as U+XXXX instead of crashing the write."""

    def test_char_decodes_real_codes_and_marks_the_rest(self):
        self.assertEqual(explode_ddr._char("44"), ",")
        self.assertEqual(explode_ddr._char("0"), "")
        self.assertEqual(explode_ddr._char(None), "")
        self.assertEqual(explode_ddr._char("56144"), "U+DB50")
        self.assertEqual(explode_ddr._char("57343"), "U+DFFF")
        self.assertEqual(explode_ddr._char("1114112"), "U+110000")

    def test_surrogate_date_separator_explodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "Repro.xml")
            with open(raw, "w", encoding="utf-16") as fh:
                fh.write(SURROGATE)
            out = os.path.join(tmp, "out")
            ex, results = explode([raw], out)
            for _src, raw_calcs, shown, uncovered in results:
                self.assertEqual(raw_calcs, shown)
                self.assertEqual(uncovered, [])
            self.assertEqual(ex.bad_lines, [])
            layout = read_all(out)[os.path.join("Repro.fmp12", "layouts", "5-Form.txt")]
            self.assertIn("separator=U+DB50", layout)


class NestedDefinitionTest(unittest.TestCase):
    """Only a real definition counts: a reference nested in a definition proves nothing."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        raw = os.path.join(cls.tmp.name, "Nested.xml")
        with open(raw, "w", encoding="utf-16") as fh:
            fh.write(NESTED_FIELD)
        cls.out = os.path.join(cls.tmp.name, "out")
        cls.ex, cls.results = explode([raw], cls.out)
        cls.script = read_all(cls.out)[os.path.join("Nested.fmp12", "scripts", "9-Check.txt")]
        with open(os.path.join(cls.out, "unresolved.tsv"), encoding="utf-8") as fh:
            cls.rows = fh.read().splitlines()[1:]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_field_named_only_by_a_lookup_is_not_a_field_of_that_table(self):
        self.assertIn("Field table=Items id=6 ", self.script)
        self.assertIn('id=6 name="" ref=missing', self.script)
        self.assertIn(os.path.join("Nested.fmp12", "scripts", "9-Check.txt") + "\tField\t6\t\tmissing", self.rows)

    def test_real_fields_still_resolve_in_both_forms(self):
        self.assertNotIn("id=1 name=sku ref=", self.script)
        self.assertNotIn("id=4 name=kept ref=", self.script)  # a table with no FieldCatalog wrapper
        self.assertEqual(len(self.rows), 1)

    def test_lookup_reference_to_a_real_field_still_resolves(self):
        self.assertFalse(any(r.startswith(os.path.join("Nested.fmp12", "tables")) for r in self.rows))

    def test_base_table_named_inside_a_definition_gets_no_file(self):
        doc = NESTED_FIELD.replace('<Lookup><Field', '<BaseTable id="88" name="Ghost"/><Lookup><Field')
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "Nested.xml")
            with open(raw, "w", encoding="utf-16") as fh:
                fh.write(doc)
            ex, _ = explode([raw], os.path.join(tmp, "out"))
            self.assertEqual(sorted(r[2] for r in ex.rows if r[1] == "tables"), ["1", "2", "3"])


class TextMarkerTest(unittest.TestCase):
    """A marker no id accounts for gets a row, once, and text that only looks like one gets none."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        raw = os.path.join(cls.tmp.name, "Marks.xml")
        with open(raw, "w", encoding="utf-16") as fh:
            fh.write(MARKERS)
        cls.out = os.path.join(cls.tmp.name, "out")
        cls.ex, cls.results = explode([raw], cls.out)
        with open(os.path.join(cls.out, "unresolved.tsv"), encoding="utf-8") as fh:
            cls.rows = [line.split("\t") for line in fh.read().splitlines()[1:]]
        with open(os.path.join(cls.out, "LEGEND.md"), encoding="utf-8") as fh:
            cls.legend = fh.read()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows_of(self, kind, prefix):
        where = os.path.join("Marks.fmp12", kind, prefix)
        return [r[1:] for r in self.rows if r[0].startswith(where)]

    def test_gates_pass(self):
        for _src, raw, shown, uncovered in self.results:
            self.assertEqual(raw, shown)
            self.assertEqual(uncovered, [])

    def test_live_calculation_marker_has_a_row_with_no_id(self):
        self.assertEqual(self.rows_of("layouts", "1-"),
                         [["Calculation", "", "Orders::<Field Missing>", "marker"]])

    def test_commented_out_marker_has_no_row_and_is_counted(self):
        self.assertEqual(self.rows_of("layouts", "2-"), [])
        self.assertEqual(self.ex.r.comment_markers, 2)

    def test_commented_out_marker_stays_in_the_object_file(self):
        layout = read_all(self.out)[os.path.join("Marks.fmp12", "layouts", "2-Commented.txt")]
        self.assertIn("/*Check ( Orders::<Field Missing> )*/ 1 // <Table Missing>", layout)

    def test_string_literal_is_not_a_marker(self):
        self.assertEqual(self.rows_of("layouts", "3-"), [])

    def test_merge_field_in_layout_text_has_one_row(self):
        self.assertEqual(self.rows_of("layouts", "4-"),
                         [["Text", "", "Orders::<Field Missing>", "marker"]])

    def test_button_step_on_a_layout_follows_the_same_rule(self):
        self.assertEqual(self.rows_of("layouts", "5-"),
                         [["Layout", "0", "", "none"], ["StepText", "", "<unknown>", "marker"],
                          ["StepText", "", "<File Missing>", "marker"]])

    def test_step_text_marker_of_an_id_reference_adds_no_row(self):
        self.assertEqual(self.rows_of("scripts", "1-"),
                         [["Field", "6", "", "missing"], ["Layout", "0", "", "none"],
                          ["StepText", "", "<unknown>", "marker"]])

    def test_none_row_does_not_absorb_a_marker(self):
        self.assertEqual(self.rows_of("scripts", "6-"),
                         [["Field", "0", "", "none"], ["StepText", "", "<Table Missing>", "marker"]])
        self.assertEqual(self.rows_of("scripts", "10-"),
                         [["Layout", "0", "", "none"], ["StepText", "", "<unknown>", "marker"]])

    def test_row_of_another_kind_does_not_absorb_a_marker(self):
        self.assertEqual(self.rows_of("scripts", "8-"),
                         [["Layout", "55", "", "missing"], ["StepText", "", "Orders::<Field Missing>", "marker"]])

    def test_mixed_step_names_the_marker_left_over(self):
        self.assertEqual(self.rows_of("scripts", "11-"),
                         [["Field", "6", "", "missing"],
                          ["StepText", "", "<unknown>", "marker"],
                          ["StepText", "", "<File Missing>", "marker"]])

    def test_field_on_a_deleted_occurrence_absorbs_a_table_marker(self):
        self.assertEqual(self.rows_of("scripts", "12-"), [["Field", "3", "", "missing"]])

    def test_calculation_and_id_rows_each_absorb_their_own_marker(self):
        self.assertEqual(self.rows_of("scripts", "13-"),
                         [["Field", "6", "", "missing"],
                          ["Calculation", "", "<Field Missing>", "marker"],
                          ["Calculation", "", "<Table Missing>", "marker"]])

    def test_step_text_copy_of_a_calculation_marker_adds_no_row(self):
        self.assertEqual(self.rows_of("scripts", "2-"),
                         [["Calculation", "", "<Function Missing>", "marker"]])

    def test_step_text_marker_alone_has_a_row(self):
        self.assertEqual(self.rows_of("scripts", "3-"), [["StepText", "", "<File Missing>", "marker"]])

    def test_comment_step_and_text_payload_are_not_markers(self):
        self.assertEqual(self.rows_of("scripts", "4-"), [])

    def test_marker_as_a_reference_name_is_missing(self):
        self.assertEqual(self.rows_of("scripts", "5-"),
                         [["TableOccurrenceReference", "-1", "<Table Missing>", "missing"]])
        self.assertIn("ref=missing", read_all(self.out)[os.path.join("Marks.fmp12", "scripts", "5-ByName.txt")])

    def test_custom_function_marker_has_a_row(self):
        self.assertEqual(self.rows_of("custom-functions", "7-"),
                         [["Calculation", "", "<Table Missing>", "marker"]])

    def test_legend_explains_the_statuses_and_the_limit(self):
        self.assertIn("Its status is `marker`.", self.legend)
        self.assertNotIn("marker-comment", self.legend)
        self.assertIn("Commented-out markers skipped in this run: 2", self.legend)
        self.assertIn("`<File Missing>`", self.legend)
        self.assertIn("marker 15", self.legend)
        self.assertIn("marker text in other languages", self.legend)


class ChecksBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        raw = os.path.join(cls.tmp.name, "Checks.xml")
        with open(raw, "w", encoding="utf-16") as fh:
            fh.write(CHECKS)
        cls.out = os.path.join(cls.tmp.name, "out")
        cls.ex, cls.results = explode([raw], cls.out)
        cls.files = read_all(cls.out)
        with open(os.path.join(cls.out, "unresolved.tsv"), encoding="utf-8") as fh:
            cls.rows = [line.split("\t") for line in fh.read().splitlines()[1:]]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows_of(self, kind, prefix):
        where = os.path.join("Checks.fmp12", kind, prefix)
        return [r[1:] for r in self.rows if r[0].startswith(where)]


class ReferenceTagCheckTest(ChecksBase):
    """FieldReference and TableOccurrenceReference are checked by id like any other reference."""

    def test_resolving_references_have_no_row(self):
        self.assertEqual(self.rows_of("scripts", "1-"), [])

    def test_field_reference_to_a_deleted_field_has_a_row(self):
        self.assertEqual(self.rows_of("scripts", "2-"), [["FieldReference", "44", "old", "missing"]])
        text = self.files[os.path.join("Checks.fmp12", "scripts", "2-GoneField.txt")]
        self.assertIn("FieldReference id=44 name=old ref=missing", text)

    def test_deleted_occurrence_has_one_row_on_the_occurrence(self):
        self.assertEqual(self.rows_of("scripts", "3-"), [["TableOccurrenceReference", "555", "GoneTO", "missing"]])
        text = self.files[os.path.join("Checks.fmp12", "scripts", "3-GoneOccurrence.txt")]
        self.assertIn("TableOccurrenceReference id=555 name=GoneTO ref=missing", text)


class MarkerWithNoRowTest(ChecksBase):
    """Every printed ref= marker has a row, in the same file."""

    def test_relationship_side_naming_a_missing_occurrence_has_a_row(self):
        row = ["RightTable", "", "GoneTO", "missing"]
        self.assertEqual(self.rows_of("relationships", "5-"), [row])
        self.assertEqual(self.rows_of("table-occurrences", "100-"), [row])  # the copy under Orders
        text = self.files[os.path.join("Checks.fmp12", "relationships", "5-Orders_GoneTO.txt")]
        self.assertIn("RightTable name=GoneTO ref=missing", text)

    def test_occurrence_with_a_missing_base_table_has_a_row(self):
        self.assertEqual(self.rows_of("table-occurrences", "101-"), [["BaseTable", "77", "GoneBase", "missing"]])
        text = self.files[os.path.join("Checks.fmp12", "table-occurrences", "101-NoBase.txt")]
        self.assertIn("# base table: missing ref=missing", text)

    def test_table_on_a_missing_data_source_has_a_row(self):
        self.assertEqual(self.rows_of("tables", "2-"), [["DataSourceRef", "", "GoneSource", "missing"]])
        self.assertIn("ref=missing", self.files[os.path.join("Checks.fmp12", "tables", "2-Linked.txt")])

    def test_ref_markers_and_id_rows_match_one_to_one_in_every_file(self):
        for raw in (CHECKS, MARKERS, GAPS, NESTED_FIELD):
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "Raw.xml")
                with open(path, "w", encoding="utf-16") as fh:
                    fh.write(raw)
                out = os.path.join(tmp, "out")
                explode([path], out)
                with open(os.path.join(out, "unresolved.tsv"), encoding="utf-8") as fh:
                    rows = [line.split("\t") for line in fh.read().splitlines()[1:]]
                for rel, text in read_all(out).items():
                    printed = len(re.findall(r"\bref=(?:none|missing|separator|external)\b", text))
                    listed = sum(1 for r in rows if r[0] == rel and r[4] != "marker")
                    self.assertEqual(printed, listed, rel)
                self.assertNotIn("None", {r[2] for r in rows})


class UnresolvedDocsTest(unittest.TestCase):
    """The docs and the generated legend say what unresolved.tsv now holds, and its limits."""

    @classmethod
    def setUpClass(cls):
        def doc(name):
            with open(os.path.join(HERE, "..", name), encoding="utf-8") as fh:
                return fh.read()
        cls.skill, cls.readme, cls.readme_ja = doc("SKILL.md"), doc("README.md"), doc("README.ja.md")
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "Marks.xml")
            with open(raw, "w", encoding="utf-16") as fh:
                fh.write(MARKERS)
            explode([raw], os.path.join(tmp, "out"))
            with open(os.path.join(tmp, "out", "LEGEND.md"), encoding="utf-8") as fh:
                cls.legend = fh.read()

    def test_skill_and_legend_name_every_checked_tag(self):
        for tag in ("Field", "FieldReference", "TableOccurrenceReference", "Table", "BaseTable", "LeftTable",
                    "RightTable", "DataSourceRef", "Script", "Layout", "ValueList", "FileReference",
                    "CustomMenu", "CustomMenuSet", "PrivilegeSet"):
            self.assertIn(f"`{tag}`", self.skill)
            self.assertIn(f"`{tag}`", self.legend)

    def test_docs_state_the_marker_forms_and_the_limit(self):
        for text in (self.skill, self.legend):
            self.assertIn("one capitalized word", text)
            self.assertIn("`<Value List Missing>`", text)
            self.assertIn("not proof", text)
            self.assertIn("ommented-out code", text)

    def test_legend_says_which_row_explains_a_step_marker(self):
        self.assertIn("same kind", self.legend)
        self.assertIn("`ref=none` or `ref=external` row explains nothing", self.legend)

    def test_readmes_mention_markers_and_the_exclusion(self):
        self.assertIn("`<Field Missing>`", self.readme)
        self.assertIn("commented-out code", self.readme)
        self.assertIn("`<Field Missing>`", self.readme_ja)
        self.assertIn("コメントアウト", self.readme_ja)

    def test_no_doc_names_the_removed_status(self):
        for text in (self.skill, self.readme, self.readme_ja, self.legend):
            self.assertNotIn("marker-comment", text)


# A switched-off option whose child holds only attributes: the DDR keeps the setting.
OFF_OPTIONS = """<?xml version="1.0" encoding="UTF-16"?>
<FMPReport type="Report" version="22.0.6">
<File name="Options.fmp12" path="host">
  <BaseTableCatalog>
    <BaseTable id="1" name="People"><FieldCatalog>
      <Field id="1" dataType="Text" fieldType="Normal" name="offList">
        <Validation valuelist="False" maxLength="False" type="Always">
          <ValueList id="7" name="Sizes"/>
        </Validation>
      </Field>
      <Field id="2" dataType="Text" fieldType="Normal" name="onList">
        <Validation valuelist="True" maxLength="False" type="Always">
          <ValueList id="7" name="Sizes"/>
        </Validation>
      </Field>
      <Field id="3" dataType="Text" fieldType="Normal" name="offLength">
        <Validation valuelist="False" maxLength="False" type="Always">
          <MaxDataLength value="10"/>
        </Validation>
      </Field>
      <Field id="4" dataType="Text" fieldType="Normal" name="onLength">
        <Validation valuelist="False" maxLength="True" type="Always">
          <MaxDataLength value="20"/>
        </Validation>
      </Field>
    </FieldCatalog></BaseTable>
  </BaseTableCatalog>
  <RelationshipGraph>
    <TableList><Table id="100" baseTableId="1" baseTable="People" name="People"/></TableList>
    <RelationshipList/>
  </RelationshipGraph>
  <ValueListCatalog>
    <ValueList id="7" name="Sizes"><Source value="Custom"/></ValueList>
  </ValueListCatalog>
</File>
</FMPReport>
"""


class InactiveAttributeChildTest(unittest.TestCase):
    """A child that holds only attributes is inactive when its option flag is False."""

    ids = {"offList": 1, "onList": 2, "offLength": 3, "onLength": 4}

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        raw = os.path.join(cls.tmp.name, "Options.xml")
        with open(raw, "w", encoding="utf-16") as fh:
            fh.write(OFF_OPTIONS)
        cls.ex, cls.results = explode([raw], os.path.join(cls.tmp.name, "out"))
        cls.table = read_all(os.path.join(cls.tmp.name, "out"))[
            os.path.join("Options.fmp12", "tables", "1-People.txt")]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def field(self, name):
        """The lines of one field's block in the table file."""
        lines = self.table.splitlines()
        start = lines.index(f"Field id={self.ids[name]} dataType=Text fieldType=Normal name={name}")
        block = [lines[start]]
        for ln in lines[start + 1:]:
            if ln.startswith("  "):
                block.append(ln)
            else:
                break
        return "\n".join(block)

    def test_switched_off_value_list_is_inactive(self):
        block = self.field("offList")
        self.assertIn("valuelist=False", block)
        self.assertIn("(inactive) ValueList id=7 name=Sizes", block)

    def test_switched_on_value_list_is_not_marked(self):
        block = self.field("onList")
        self.assertIn("valuelist=True", block)
        self.assertNotIn("(inactive)", block)
        self.assertIn("ValueList id=7 name=Sizes", block)

    def test_switched_off_max_length_is_inactive(self):
        block = self.field("offLength")
        self.assertIn("maxLength=False", block)
        self.assertIn("(inactive) MaxDataLength value=10", block)

    def test_switched_on_max_length_is_not_marked(self):
        block = self.field("onLength")
        self.assertIn("maxLength=True", block)
        self.assertNotIn("(inactive)", block)

    def test_value_list_grep_counts_only_the_active_use(self):
        active = [ln for ln in self.table.splitlines()
                  if "ValueList id=7 name=" in ln and "(inactive)" not in ln]
        self.assertEqual(len(active), 1)


class JapaneseNameTest(unittest.TestCase):
    """Japanese names keep their letters in paths, and two file names never share a folder."""

    def test_japanese_names_keep_their_name_and_do_not_collide(self):
        doc = ('<?xml version="1.0" encoding="UTF-16"?><FMPReport type="Report" version="22.0.6">'
               '<File name="{}" path="host"><BaseTableCatalog>'
               '<BaseTable id="12" name="請求書"><FieldCatalog/></BaseTable>'
               '</BaseTableCatalog></File></FMPReport>')
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, name in enumerate(["請求書?.fmp12", "請求書*.fmp12"]):
                paths.append(os.path.join(tmp, f"{i}.xml"))
                with open(paths[-1], "w", encoding="utf-16") as fh:
                    fh.write(doc.format(name))
            ex, _ = explode(paths, os.path.join(tmp, "out"))
            rels = sorted(row[5] for row in ex.rows)
            self.assertEqual(len(set(os.path.dirname(os.path.dirname(r)) for r in rels)), 2)
            for rel in rels:
                self.assertTrue(rel.startswith("請求書_.fmp12--"))
                self.assertTrue(rel.endswith(os.path.join("tables", "12-請求書.txt")))
        self.assertEqual(explode_ddr.slug("a/b:c*?.txt."), "a_b_c_.txt")
        self.assertEqual(len(explode_ddr.slug("請" * 100, 80)), 66)  # byte cap, whole characters


if __name__ == "__main__":
    unittest.main()
