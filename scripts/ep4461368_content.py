"""Reviewed drafting text for the EP 4461368 A1 reconstruction."""

BACKGROUND = (
    "The p53 pathway responds to cellular stress and can initiate cell-cycle arrest or cell death. "
    "MDM2 restrains p53 activity. Many MDM2-directed agents were designed to interfere with the "
    "MDM2–p53 interaction and thereby restore p53 activity. Their effect can depend on retention "
    "of a functional p53 pathway. The reference publication discusses reduced usefulness in "
    "p53-mutant or p53-deficient settings and tolerability concerns for some approaches.",
    "A distinct pool of MDM2 can be recruited to chromatin independently of p53. This pool, "
    "designated C-MDM2, has been associated with transcriptional control of serine and glycine "
    "metabolism. These pathways contribute to anabolic metabolism, redox regulation and "
    "nucleotide synthesis. Chromatin recruitment and whole-cell MDM2 expression are separate "
    "features and may need distinct assays to identify them.",
    "WO 2023/012343 A1 describes inhibition of IL-6 signalling in cancers associated with "
    "chromatin recruitment of MDM2. Its disclosed points of intervention include IL-6, its receptor, "
    "the ligand–receptor complex, gp130 and STAT3. This approach concerns a signalling pathway "
    "linked to recruitment of MDM2.",
    "WO 2016/049453 A1 describes the pyrido[b]indole SP-141 as a small molecule directed against "
    "MDM2. The reference publication discusses SP-141 in relation to cells with different p53 "
    "statuses and identifies drug developability as an unresolved issue. These disclosures motivate "
    "investigation of compounds acting on chromatin-associated MDM2 and of properties that can "
    "affect formulation and exposure.",
    "EP 4461368 A1 discloses the chemical series, numbered compounds, uses and preparation "
    "routes reconstructed in this document. This draft combines those published factual records "
    "with project notebook and assay entries for Compounds 1, 2, 3 and 14. The source of the "
    "reported observations is indicated where the records differ.",
)

DEFINITIONS = (
    "Halogen denotes fluorine, chlorine, bromine or iodine. Fluorine, chlorine and bromine are "
    "examples of the narrower selection disclosed for this series.",
    "A C₁–C₆ alkyl group is a saturated, acyclic group with one to six carbon atoms, arranged in "
    "a linear or branched chain. Representative groups include methyl, ethyl, propyl, "
    "isopropyl, butyl and pentyl.",
    "A C₂–C₆ alkenyl group is a linear or branched acyclic group having two to six carbon atoms "
    "and at least one carbon–carbon double bond. Multiple double bonds may be conjugated or isolated.",
    "A C₃–C₆ cycloalkyl group is a saturated cyclic hydrocarbon substituent containing three to "
    "six carbon atoms in the ring. Cyclopropyl, cyclobutyl, cyclopentyl and cyclohexyl are examples.",
    "A C₁–C₆ alkoxy group is an alkyl group attached through oxygen. The carbon count applies "
    "to the alkyl portion. Examples include methoxy, ethoxy, propoxy, isopropoxy and butoxy.",
    "Pharmaceutically acceptable salt denotes a salt suitable for the intended pharmaceutical "
    "use, taking account of tolerability and the expected benefit–risk balance. An ionisable "
    "compound can form an addition salt with a suitable acid or base. Example acid-addition "
    "forms include hydrochloride, hydrobromide, phosphate, sulfate, oxalate, fumarate, citrate, "
    "tartrate, maleate, acetate, formate, trifluoroacetate and mesylate. The counterion and "
    "composition of the isolated solid are specified when established.",
    "Further salt examples in the reference disclosure include adipate, alginate, aspartate, "
    "benzenesulfonate, benzoate, bisulfate, borate, butyrate, camphorate, camphorsulfonate, "
    "cyclopentanepropionate, digluconate, dodecylsulfate, ethanesulfonate, glucoheptonate, "
    "glycerophosphate, gluconate, hemisulfate, heptanoate, hexanoate and hydroiodide. Other "
    "examples are 2-hydroxyethanesulfonate, lactobionate, lactate, laurate, lauryl sulfate, "
    "malate, malonate, 2-naphthalenesulfonate, nicotinate, nitrate, oleate, palmitate, "
    "pamoate, pectinate, persulfate, 3-phenylpropionate, pivalate, propionate, stearate, "
    "succinate, thiocyanate, p-toluenesulfonate, undecanoate and valerate. Acid addition or ion "
    "exchange may be used where the ionisable structure and intended salt permit.",
    "A hydrate is a compound or salt associated with water in a solid form. A solvate is a "
    "compound or salt associated with solvent molecules in a solid form. The presence and "
    "stoichiometry of associated molecules may be determined for the individual material.",
    "Enantiomers are a pair of non-superimposable mirror-image stereoisomers. Diastereoisomers "
    "are stereoisomers outside such a mirror-image pair. The structural description encompasses "
    "individual stereoisomers where they exist and mixtures, including racemic mixtures.",
    "A crystalline form has long-range structural order. An amorphous form lacks such long-range "
    "order. The description of possible solid forms does not assign a crystal phase or a "
    "polymorph to an individual example in the absence of solid-state characterisation.",
    "C-MDM2 denotes chromatin-bound MDM2. IC₅₀ denotes the concentration associated with a "
    "half-maximal inhibitory response in the specified assay. A reported value below a threshold "
    "records an upper bound for that endpoint.",
)

SCOPE = (
    "R₁ is a C₁–C₆ alkyl, C₃–C₆ cycloalkyl, C₂–C₆ alkenyl or C₁–C₆ alkoxy group, "
    "with one or two methylene units optionally replaced by –O–, –S– or –NH–, and "
    "with optional substitution by one or two groups selected from hydroxy and C₁–C₆ alkoxy"
)
_RING_VARIABLES = (
    "X and Y are each independently –CH=, –CR₃= or –N=, Z₁ and Z₂ are each independently "
    "–CH₂–, =CH– or =N–, and R₃ is hydrogen or halogen"
)
_BONDS = (
    "bonds a, b, c and d are each independently single or double, R₂ is absent when bond b is "
    "double and is hydrogen when bond b is single, and Z₁ and Z₂ are both –CH₂– when bonds c and d "
    "are both single"
)

PROCESS_DESCRIPTION = (
    "The routes in this subsection are publication-derived. Formula (II) identifies the "
    "condensation product of the pyrrolopyridinylethylamine of formula (III) and the aldehyde "
    "of formula (IV). The bond labels c and d have the same role as in formula (I).",
    "In Scheme 1, the amine and aldehyde are condensed under an inert atmosphere in a dry "
    "aprotic solvent. Molecular sieves or another compatible drying agent can be used to "
    "remove water during imine formation. The resulting imine is then available for the "
    "Pictet–Spengler ring closure.",
    "The cyclisation can use a Lewis acid, including aluminium chloride or boron trifluoride "
    "etherate, in a dry organic solvent. The resulting member of formula (Ia) has single bonds "
    "a and b and carries hydrogen at R₂. In representative thermal conditions the "
    "publication describes 40–68 °C for 14–18 hours, followed by cooling.",
    "A separate aromatisation step can convert an intermediate of formula (Ia) to an aromatic "
    "member of formula (Ib). Potassium permanganate or copper bromide are cited as oxidants. "
    "In formula (Ib), a and b are double bonds and R₂ is absent. Whether c and d are single or "
    "double depends on the aldehyde-derived ring system. In particular, a saturated outer ring "
    "and a saturated central ring are different structural features.",
    "Scheme 2 gives alternative paths to formula (Ib). One path uses an acid-mediated reaction "
    "of (III) and (IV), followed by a palladium-on-carbon treatment at reflux. Representative "
    "acids include trifluoroacetic acid, p-toluenesulfonic acid and diphenyl phosphate. "
    "The publication lists xylene, mesitylene, ethanol and octane as solvent options for the "
    "second operation.",
    "The other path uses microwave heating in an aprotic polar solvent. The source lists "
    "ytterbium triflate with trimethylsilyl chloride, other Lewis acids, or Pd/C with lithium "
    "carbonate as catalyst systems. It gives 100–200 °C as a general temperature interval. "
    "The quantities and conditions of a worked preparation are governed by its own record.",
    "The published tables identify salt forms by counterion. Example 4 sets out one hydrochloride "
    "preparation. An analogous acid-addition concept can describe the corresponding salts, but "
    "isolation conditions, yield and salt stoichiometry for each tabled material require "
    "an individual preparation record.",
)

INTERMEDIATES = (
    "The publication gives a four-stage preparation of "
    "2-(5-methoxy-1H-pyrrolo[3,2-b]pyridin-3-yl)ethanamine. This is the methoxy-bearing member "
    "of formula (III) used to illustrate assembly of the compound series.",
    "Intermediate stage 1. Under argon, 4,4-diethoxybutan-1-amine (3.6 mL, 20.8 mmol) and "
    "triethylamine (7.2 mL) in dry dichloromethane (25 mL) were cooled to 0 °C. Acetic "
    "anhydride (11.8 mL) was added dropwise, and the mixture was refluxed for 2 hours. "
    "After cooling, the mixture was neutralised with saturated sodium carbonate. The organic "
    "work-up used dichloromethane extraction, sodium carbonate and brine washes, and magnesium "
    "sulfate drying. The N-(4,4-diethoxybutyl)acetamide was carried forward as crude material.",
    "Intermediate stage 2. 6-Methoxypyridin-3-amine (2.8 g, 22.5 mmol) in 6 N hydrochloric acid "
    "(28 mL) was diazotised at 0 °C using sodium nitrite (1.6 g in 14 mL of water). After "
    "30 minutes, tin chloride dihydrate (12.7 g in 28 mL of 6 N hydrochloric acid) was added at "
    "0 °C. The mixture was held at 0 °C for a further 2 hours and adjusted to pH 12 with "
    "40% potassium hydroxide. Ethyl acetate extraction and drying gave crude "
    "5-hydrazinyl-2-methoxypyridine.",
    "Intermediate stage 3. The acetamide (2.8 g, 13.9 mmol) and the hydrazinylpyridine (1.5 g) "
    "were reacted in 5% aqueous sulfuric acid (40 mL) at reflux for 2.5 hours. After cooling and "
    "neutralisation with sodium carbonate, the product was extracted with ethyl acetate and "
    "purified by silica gel chromatography using ethyl acetate followed by ethyl "
    "acetate/methanol (90:10). This Fischer cyclisation afforded "
    "N-[2-(5-methoxy-1H-pyrrolo[3,2-b]pyridin-3-yl)ethyl]acetamide.",
    "Intermediate stage 4. The protected pyrrolopyridinylethylamine (1.4 g, 6.1 mmol) was "
    "heated at reflux in 2 M aqueous sulfuric acid (80 mL) for 16 hours. After cooling, "
    "1 M sodium hydroxide was used to reach pH 9–10. Ethyl acetate extraction, a water "
    "wash, magnesium sulfate drying and concentration afforded the free ethylamine.",
)

CLINICAL_CONTEXT = (
    "A composition embodiment comprises a compound of formula (I), or a pharmaceutically "
    "acceptable salt thereof, and a pharmaceutically acceptable carrier. The choice of carrier "
    "can depend on the selected route, solubility and stability of the active substance. A "
    "finished formulation and its performance require a separate formulation record.",
    "The reference publication describes treatment embodiments for tumours showing chromatin-bound "
    "MDM2, including liposarcoma, melanoma and acute myeloid leukaemia. It discusses initial "
    "treatment of patients without prior anticancer drug treatment as well as treatment after "
    "radiotherapy, chemotherapy or immunotherapy. The latter embodiment includes tumours that "
    "show recruitment of MDM2 to chromatin following earlier treatment.",
    "The reported IB111 studies concern a preclinical liposarcoma model. The supplied materials "
    "give no human treatment outcomes, no head-to-head prior-therapy comparison and no equivalent "
    "in vivo melanoma or acute myeloid leukaemia experiment. The medical-use and treatment-line "
    "claims below are drafting embodiments drawn from the publication.",
)

ASSAYS = (
    "### Published assay 1. MDM2 degradation in IB111 and comparator cells",
    "EP 4461368 A1, Example 5, compares the C-MDM2-positive IB111 model with cells identified "
    "as Hpac/ZR75.1 without chromatin recruitment. For the detailed procedure, 500,000 cells "
    "were plated per well in six-well Sarstedt plates with complete DMEM. Conditions were set up "
    "in triplicate. Test compound was added 24 hours after plating. The collection time specified "
    "in the detailed procedure is 18 hours after addition.",
    "Western blot. The source describes collection in Laemmli buffer followed by boiling and "
    "resolution on an 8% acrylamide gel. It does not specify the sample load, transfer membrane "
    "and conditions, blot primary-antibody dilution, loading control or quantitation method.",
    "Immunofluorescence. Cells were fixed for 15 minutes with 4% paraformaldehyde. "
    "Permeabilisation used PBS with 0.1% Triton for 15 minutes at room temperature. "
    "After blocking in PBS with 0.3% BSA for 1 hour at room temperature, incubation with "
    "mouse monoclonal anti-MDM2 antibody MABE340 (Millipore) proceeded overnight at 4 °C.",
    "An Alexa 488-conjugated anti-mouse IgG secondary antibody (Thermo Fisher) was used for "
    "45 minutes at room temperature. Coverslips were mounted using Mowiol (Biovalley) "
    "with DAPI (Sigma) and imaged using a Zeiss Apotome. Antibody dilutions and image-analysis "
    "parameters are not reported in the publication.",
    "The overview in paragraph [0160] describes 72 hours of treatment, whereas paragraph [0162] "
    "specifies collection after 18 hours. The extract preserves both statements. The reference "
    "grading in Table III is +++ for at least 80%, ++ for 40% to below 80%, + for 25% to below "
    "40%, and negative for values below 25%. The laboratory extract is identified separately.",
    "### Published assay 2. Sulforhodamine B cell viability",
    "EP 4461368 A1, Example 6, describes 96-well Sarstedt plates containing complete DMEM and "
    "5,000 cells per well. Each condition was evaluated in triplicate. The publication describes "
    "serial compound dilutions, added 24 hours after seeding, without listing the individual "
    "dose concentrations or the concentration range.",
    "The detailed procedure calls for fixation 48 hours after compound addition using "
    "10% trichloroacetic acid, followed by staining with 0.4% sulforhodamine B in 1% acetic acid. "
    "Bound dye was solubilised in 10 mM Tris–HCl. Absorbance was recorded at 560 nm with a "
    "PHERAstar FSX reader.",
    "The overview states 72 hours of treatment, while the detailed sequence is 24 hours before "
    "compound addition plus 48 hours of exposure. The published results report IC₅₀ below "
    "500 nM in IB111 for compounds 1, 4, 10–16. The authors reported lower activity in the "
    "Hpac/ZR75.1 comparator. The laboratory extract independently lists a below-500 nM "
    "threshold for sample codes mapped to compounds 1, 2, 3 and 14.",
    "### Published assay 3. IB111 xenograft",
    "In EP 4461368 A1, Example 7, nude mice carrying IB111 liposarcoma xenografts were "
    "assigned at 10 animals per group. The publication describes pathogen-free housing and "
    "ethics approval CEEA-LR-12067. Treatment began at a tumour volume of 100 mm³. The "
    "published regimen was intraperitoneal administration at 20 mg/kg once daily for three weeks.",
    "The publication reports a tumour reduction greater than 75% for one unnamed member "
    "of formula (I). It does not provide the identification of that member, a dose–response, "
    "the raw tumour measurements or the precise comparator and calculation method. The "
    "separate project CSV associates the observation with sample D4, mapped nominally to "
    "Compound 14. This mapping does not identify the compound tested in the published study.",
)


def claims(names: dict[int, str]) -> list[str]:
    listing = ", ".join(f"({n}) {name}" for n, name in names.items())
    return [
        f"1. A compound of formula (I), or a pharmaceutically acceptable salt thereof, wherein {SCOPE}, "
        f"{_RING_VARIABLES}, and {_BONDS}.\n![Formula (I), showing the atom positions and bonds a to d.](formula-i.png)",
        "2. The compound of claim 1, wherein R₁ is a C₁–C₄ alkoxy group optionally substituted with "
        "one or two hydroxy or C₁–C₂ alkoxy groups, including methoxy.",
        "3. The compound of claim 1, wherein (i) bonds c and d are double and X, Y, Z₁ and Z₂ are "
         "all –CH=, or Y and Z₁ are nitrogen and X and Z₂ are –CH=, or exactly one of X, Y, Z₁ and Z₂ is nitrogen with the "
        "remaining sites –CH=, or (ii) bonds c and d are single, X and Y are –CH= and Z₁ and Z₂ are –CH₂–.",
        "4. The compound of claim 1, wherein bonds a and b are both double with R₂ absent or "
        "both single with R₂ being hydrogen.",
        f"5. The compound of claim 1, selected from {listing}.",
        "6. A pharmaceutical composition comprising a compound or pharmaceutically acceptable "
        "salt of claim 1 and a pharmaceutically acceptable carrier.",
        "7. A compound or pharmaceutically acceptable salt of claim 1 for use as a medicament.",
        "8. The compound or salt for use according to claim 7, wherein the use is treatment of "
        "cancer exhibiting chromatin recruitment of MDM2 selected from liposarcoma, melanoma and "
        "acute myeloid leukaemia.",
        "9. The compound or salt for use according to claim 8, wherein the treatment is first-line "
        "therapy for a patient who has received no prior anticancer drug for the cancer.",
        "10. The compound or salt for use according to claim 8, wherein the treatment is second-line "
        "therapy following radiotherapy, chemotherapy or immunotherapy, including treatment of a "
        "tumour in which chromatin recruitment of MDM2 is observed following the prior therapy.",
        "11. A process for preparing a compound of claim 1 comprising Pictet–Spengler cyclisation of "
        "an imine of formula (II) in an organic solvent under an inert atmosphere with an acid "
        "catalyst to produce formula (Ia) having single bonds a and b and R₂ as hydrogen, with "
        "optional oxidative aromatisation to produce formula (Ib) having double bonds a and b "
        "and R₂ absent.\n![Imine of formula (II).](formula-ii.png)",
        "12. A process for preparing an aromatic compound of claim 1 with double bonds a and b and "
        "R₂ absent, comprising reacting a pyrrolopyridinylethylamine of formula (III) with an "
        "aldehyde of formula (IV) either by acid-promoted condensation under an inert atmosphere "
        "followed by palladium-on-carbon treatment under reflux or by catalytic microwave heating "
        "in an aprotic polar solvent.\n![Ethylamine (III) and aldehyde (IV).](formula-iii-iv.png)",
    ]
