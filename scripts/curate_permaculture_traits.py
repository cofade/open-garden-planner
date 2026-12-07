"""Reproduce the reviewed F1 food-forest niche and function annotations.

Classification and evidence: docs/08-crosscutting-concepts/README.md, section 8.26.
This is an explicit curation table, never inference from gallery categories.
"""

import json
from pathlib import Path

LAYERS = {
    "canopy": "Juglans regia|Quercus robur|Acer platanoides|Betula pendula|Salix alba|Pinus sylvestris|Picea abies",
    "sub_canopy": "Malus domestica|Prunus avium|Pyrus communis|Prunus domestica|Prunus persica|Ficus carica|Olea europaea|Citrus limon|Citrus sinensis|Magnolia x soulangeana|Acer palmatum|Trachycarpus fortunei",
    "shrub": "Rosmarinus officinalis|Salvia officinalis|Lavandula angustifolia|Buxus sempervirens|Rhododendron ponticum|Vaccinium corymbosum|Rubus idaeus|Rubus fruticosus|Ribes uva-crispa|Ribes rubrum|Ilex aquifolium|Juniperus communis|Forsythia x intermedia|Syringa vulgaris|Sambucus nigra|Ligustrum vulgare|Viburnum opulus|Berberis vulgaris|Camellia japonica|Spiraea japonica|Rosa rugosa|Hydrangea macrophylla|Hibiscus syriacus|Fargesia murielae",
    "ground_cover": "Fragaria ananassa|Thymus vulgaris|Chamaemelum nobile|Tropaeolum majus|Viola x wittrockiana",
    "root": "Daucus carota|Beta vulgaris|Raphanus sativus|Allium cepa|Allium sativum|Solanum tuberosum|Ipomoea batatas|Pastinaca sativa",
    "vine": "Cucumis sativus|Cucurbita maxima|Pisum sativum|Cucumis melo|Citrullus lanatus|Phaseolus coccineus|Lathyrus odoratus|Clematis vitalba|Wisteria sinensis|Jasminum officinale|Vitis vinifera",
    "herbaceous": "Solanum lycopersicum|Capsicum annuum|Capsicum chinense|Solanum melongena|Cucurbita pepo|Phaseolus vulgaris|Spinacia oleracea|Lactuca sativa|Brassica oleracea var. capitata|Brassica oleracea var. botrytis|Brassica oleracea var. italica|Brassica oleracea var. gemmifera|Brassica rapa subsp. pekinensis|Allium porrum|Allium schoenoprasum|Petroselinum crispum|Ocimum basilicum|Coriandrum sativum|Anethum graveolens|Foeniculum vulgare|Mentha spicata|Origanum vulgare|Valeriana officinalis|Echinacea purpurea|Apium graveolens|Asparagus officinalis|Rheum rhabarbarum|Zea mays|Cichorium intybus|Cichorium endivia|Eruca vesicaria|Brassica napus|Cynara scolymus|Vicia faba|Helianthus annuus|Tagetes erecta|Borago officinalis|Melissa officinalis|Hyssopus officinalis|Linum usitatissimum|Calendula officinalis|Brassica oleracea var. acephala|Tulipa gesneriana|Narcissus pseudonarcissus|Dahlia pinnata|Paeonia lactiflora|Iris germanica|Lilium candidum|Zinnia elegans|Cosmos bipinnatus|Symphyotrichum novi-belgii|Chrysanthemum x morifolium|Pelargonium x hortorum|Petunia x atkinsiana|Crocus vernus|Miscanthus sinensis",
}
# The 41 Arizona lower-desert records (#1042). Their niches follow the same rules as above;
# their other data is hand-compiled and uncited (resources/data/PROVENANCE.md).
ARIZONA_LAYERS = {
    "canopy": "Phoenix dactylifera|Prosopis velutina|Tipuana tipu|Washingtonia robusta|Azadirachta indica",
    "sub_canopy": "Punica granatum|Ziziphus jujuba|Eriobotrya japonica|Citrus x paradisi|Citrus x aurantiifolia|Citrus reticulata|Prunus armeniaca|Carnegiea gigantea|Parkinsonia florida|Olneya tesota|Vachellia farnesiana|Chilopsis linearis|Moringa oleifera|Bauhinia variegata",
    "shrub": "Opuntia ficus-indica|Nerium oleander|Leucophyllum frutescens|Caesalpinia pulcherrima|Tecoma stans|Larrea tridentata|Simmondsia chinensis|Encelia farinosa|Lantana camara",
    "root": "Pachyrhizus erosus",
    "vine": "Bougainvillea spectabilis|Cucurbita moschata",
    "herbaceous": "Hesperaloe parviflora|Agave americana|Agave parryi|Aloe vera|Echinocactus grusonii|Abelmoschus esculentus|Vigna unguiculata|Phaseolus acutifolius|Hibiscus sabdariffa|Brassica juncea",
}
for _layer, _names in ARIZONA_LAYERS.items():
    LAYERS[_layer] += "|" + _names
# A nitrogen_fixer entry needs a cited source in main()'s list and in section 8.26. Not
# recorded for lack of a checkable positive source: Parkinsonia florida (Felker & Clark
# 1981 found no nodulation), Bauhinia variegata, Caesalpinia pulcherrima (non-nodulating
# lineages); Moringa oleifera and Azadirachta indica are not legumes.
FUNCTIONS = {
    "nitrogen_fixer": "Phaseolus vulgaris|Phaseolus coccineus|Pisum sativum|Vicia faba"
    "|Prosopis velutina|Vigna unguiculata|Phaseolus acutifolius|Pachyrhizus erosus"
    "|Vachellia farnesiana|Olneya tesota|Tipuana tipu",
    "pollinator_attractor": "Borago officinalis|Symphyotrichum novi-belgii|Fragaria ananassa",
    "ground_cover": "Fragaria ananassa|Cucurbita maxima",
}


def main() -> None:
    path = Path(__file__).resolve().parents[1] / "src/open_garden_planner/resources/data/plant_species.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    niches = {name: layer for layer, names in LAYERS.items() for name in names.split("|")}
    assert set(niches) == {r["scientific_name"] for r in data["plants"]}
    for record in data["plants"]:
        name = record["scientific_name"]
        record["permaculture_layer"] = niches[name]
        record["functions"] = [f for f, names in FUNCTIONS.items() if name in names.split("|")]
    data["sources"] += [
        "University of Minnesota legume/rhizobia guidance (bean, pea, broad bean fixation): https://blog-fruit-vegetable-ipm.extension.umn.edu/2022/01/rhizobia-inoculation-for-organic.html",
        "RHS Plants for Pollinators (borage, aster, strawberry): https://www.rhs.org.uk/science/research/plants-for-pollinators",
        "Cornell Three Sisters (bean fixation, squash ground cover): https://warren.cce.cornell.edu/gardening-landscape/warren-county-master-gardener-articles/creating-a-three-sisters-garden",
        "Penn State walnut tolerance (observational): https://extension.psu.edu/landscaping-and-gardening-around-walnuts-and-other-juglone-producing-plants",
        "USDA Forest Service FEIS, Prosopis velutina species review (velvet mesquite fixation; cites Felker & Clark 1980, Plant and Soil 57:177-186): https://www.fs.usda.gov/database/feis/plants/tree/provel/all.html",
        "SARE, Managing Cover Crops Profitably, 3rd ed., Cowpeas (cowpea nodulation and fixation): https://www.sare.org/publications/managing-cover-crops-profitably/legume-cover-crops/cowpeas/",
        "Somasegaran, Hoben & Lewinson 1991, Can. J. Microbiol. 37:497-503 (tepary bean nodulation and N2 fixation with Bradyrhizobium): https://www.ctahr.hawaii.edu/bnf/Downloads/Bibliography/Symbiotic%20interactions%20of%20P.%20acutifolius%20and%20P.%20acutifolius%20x%20P.%20vularis%20hybrid,%20Somasegaran%20et%20al,%201990.PDF",
        "Fuentes et al. 2002, J. Gen. Appl. Microbiol. 48:181-191 (root-nodule bacteria of jicama, Pachyrhizus erosus): https://www.jstage.jst.go.jp/article/jgam/48/4/48_4_181/_article",
        "IUCN SSC Global Invasive Species Database, Acacia farnesiana (= Vachellia farnesiana; fixes nitrogen with Rhizobium): https://www.iucngisd.org/gisd/speciesname/Acacia+farnesiana",
        "Winrock International NFTA 92-08, Olneya tesota (desert ironwood nodulation; cites Felker & Clark 1981, Oecologia 48:292-293): https://winrock.org/olneya-tesota-a-potential-food-crop-for-hot-arid-zones/",
        "World Agroforestry (ICRAF) Agroforestree Database, Tipuana tipu (fixes atmospheric nitrogen): https://apps.worldagroforestry.org/treedb2/speciesprofile.php?Spid=1648",
    ]
    data["sources"] = list(dict.fromkeys(data["sources"]))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
