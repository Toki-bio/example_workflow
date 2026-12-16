"""Offline unit tests for edt.py (no network). Run:  python -X utf8 -m unittest discover -s tests"""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline", "triage"))
import edt


class TestClinvarTiers(unittest.TestCase):
    def test_pathogenic(self):
        self.assertEqual(edt.clinvar_tiers({"clnsig": "Pathogenic", "clnsigconf": ""})[0], ["T1a"])
        self.assertEqual(edt.clinvar_tiers({"clnsig": "Pathogenic/Likely_pathogenic", "clnsigconf": ""})[0], ["T1a"])

    def test_conflicting_with_pathogenic_submissions_is_T1b_not_T1a(self):
        # the substring trap: "Conflicting_classifications_of_pathogenicity" contains "pathogenic"
        cv = {"clnsig": "Conflicting_classifications_of_pathogenicity",
              "clnsigconf": "Pathogenic(7)|Likely_pathogenic(1)|Uncertain_significance(1)"}
        self.assertEqual(edt.clinvar_tiers(cv)[0], ["T1b"])

    def test_conflicting_without_pathogenic_is_no_tier(self):
        cv = {"clnsig": "Conflicting_classifications_of_pathogenicity",
              "clnsigconf": "Uncertain_significance(2)|Likely_benign(1)"}
        self.assertEqual(edt.clinvar_tiers(cv)[0], [])

    def test_benign_is_flagged_not_excluded(self):
        t, notes = edt.clinvar_tiers({"clnsig": "Benign", "clnsigconf": ""})
        self.assertEqual(t, [])
        self.assertTrue(any("NOT excluded" in n for n in notes))


class TestTiersFor(unittest.TestCase):
    genes = {"GENE1": {"gene": "GENE1"}}

    def ann(self, **kw):
        d = {"vep_status": "ok", "vep_gene": "GENE1", "all_genes": "GENE1",
             "any_protein_altering": "missense_variant", "gnomade_af": "", "gnomadg_af": ""}
        d.update(kw)
        return d

    def test_benign_label_does_not_remove_t2(self):
        t, af, inp, notes, _ = edt.tiers_for({"gene_span": "GENE1"}, self.ann(), {"clnsig": "Benign", "clnsigconf": ""},
                                             self.genes, 0.001, 0.01)
        self.assertIn("T2", t)
        self.assertTrue(inp)

    def test_unannotated_variant_in_pheno_gene_is_kept(self):
        t, *_ = edt.tiers_for({"gene_span": "GENE1"}, {"vep_status": "NOT_ANNOTATED_KEEP"}, None, self.genes, 0.001, 0.01)
        self.assertIn("T2", t)

    def test_discordant_exome_genome_uses_lower_af_and_flags(self):
        t, af, inp, notes, af_max = edt.tiers_for({"gene_span": "GENE1"}, self.ann(gnomade_af="1e-5", gnomadg_af="0.016"),
                                                  None, self.genes, 0.001, 0.01)
        self.assertIn("T2", t)
        self.assertEqual(af_max, 0.016)
        self.assertTrue(any("discordant" in n for n in notes))

    def test_common_variant_not_T2(self):
        t, *_ = edt.tiers_for({"gene_span": "GENE1"}, self.ann(gnomade_af="0.05", gnomadg_af="0.05"), None, self.genes, 0.001, 0.01)
        self.assertNotIn("T2", t)


class TestScoringAdjust(unittest.TestCase):
    def test_single_het_in_recessive_gene_is_penalised(self):
        adj, notes = edt.call_adjust({"gt": "0/1", "ad": "30,30", "dp": "60", "qual": "500"}, {"moi": "BIALLELIC, autosomal"}, 1e-5)
        self.assertLess(adj, 0)
        self.assertTrue(any("carrier" in n for n in notes))

    def test_dominant_het_gets_bonus(self):
        adj, _ = edt.call_adjust({"gt": "0/1", "ad": "30,30", "dp": "60", "qual": "500"}, {"moi": "MONOALLELIC, autosomal"}, 0)
        self.assertGreater(adj, 0)

    def test_low_allele_balance_flagged(self):
        adj, notes = edt.call_adjust({"gt": "0/1", "ad": "88,12", "dp": "100", "qual": "500"}, {"moi": "MONOALLELIC"}, 0)
        self.assertTrue(any("allele balance" in n for n in notes))

    def test_common_variant_demoted_but_kept(self):
        adj, notes = edt.call_adjust({"gt": "0/1", "ad": "10,10", "dp": "20", "qual": "100"}, {}, 0.016)
        self.assertLessEqual(adj, -4)
        self.assertTrue(any("COMMON" in n for n in notes))


class TestRequiredGenes(unittest.TestCase):
    """Cohort rule (docs/COHORT_NOTES.md): --require genes join the phenotype set whatever PanelApp/HPO say."""

    def test_symbols_and_gene_list_file_are_added_and_recorded(self):
        import tempfile
        genes = {"SCN1A": {"gene": "SCN1A", "sources": {"PanelAppUK:1:green"}, "moi": set()}}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "lsd.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# attention genes\nGBA1 GBA\nGAA\n\nSMPD1\n")
            added = edt.add_required_genes(genes, [path, "GLA", "SCN1A"])
        self.assertEqual(added, ["GBA1", "GAA", "SMPD1", "GLA", "SCN1A"])
        self.assertEqual(set(genes), {"SCN1A", "GBA1", "GAA", "SMPD1", "GLA"})
        self.assertNotIn("GBA", genes)                                   # aliases are not separate genes
        self.assertEqual(genes["GBA1"]["sources"], {"required"})
        self.assertEqual(genes["SCN1A"]["sources"], {"PanelAppUK:1:green", "required"})  # existing row kept

    def test_required_gene_variant_is_in_phenotype_set(self):
        genes = {}
        edt.add_required_genes(genes, ["GBA1"])
        ann = {"vep_status": "ok", "vep_gene": "GBA1", "all_genes": "GBA1",
               "any_protein_altering": "missense_variant", "gnomade_af": "", "gnomadg_af": ""}
        t, af, in_pheno, notes, _ = edt.tiers_for({"gene_span": "GBA1"}, ann, None, genes, 0.001, 0.01)
        self.assertTrue(in_pheno)
        self.assertIn("T2", t)

    def test_nothing_required_is_a_no_op(self):
        genes = {}
        self.assertEqual(edt.add_required_genes(genes, None), [])
        self.assertEqual(genes, {})


class TestVepSummary(unittest.TestCase):
    def test_frequency_uses_only_the_samples_alt_allele(self):
        rec = {"input": "1 100 . A G . . .", "most_severe_consequence": "missense_variant",
               "transcript_consequences": [{"gene_symbol": "G", "biotype": "protein_coding", "consequence_terms": ["missense_variant"], "impact": "MODERATE"}],
               "colocated_variants": [{"id": "rs1", "frequencies": {"G": {"gnomade": 1e-5}, "T": {"gnomade": 0.3}}}]}
        self.assertEqual(edt.summarise_vep(rec)["gnomade_af"], 1e-5)


class TestNirvana(unittest.TestCase):
    def _write(self, positions):
        import gzip, json, tempfile
        path = os.path.join(tempfile.mkdtemp(), "t.json.gz")
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump({"header": {}, "positions": positions}, f)
        return path

    def test_snv_indel_keys_and_transcript_choice(self):
        tx_mane = {"transcript": "NM_1.1", "bioType": "mRNA", "hgnc": "GENEA", "isManeSelect": True, "isCanonical": True,
                   "consequence": ["missense_variant"], "hgvsp": "NP_1.1:p.(Arg7Gln)", "hgvsc": "NM_1.1:c.20G>A"}
        tx_other = {"transcript": "ENST9.1", "bioType": "lncRNA", "hgnc": "OVERLAPGENE", "isCanonical": True,
                    "consequence": ["upstream_gene_variant"]}
        pos = [
            {"chromosome": "chr1", "position": 100, "refAllele": "G", "altAlleles": ["A"],
             "variants": [{"begin": 100, "refAllele": "G", "altAllele": "A", "transcripts": [tx_other, tx_mane],
                           "gnomad-exome": {"allAf": 1e-6}, "revel": {"score": 0.9}}]},
            # VCF deletion CAG>C at 200 : Nirvana drops the anchor base -> begin 201, ref AG, alt -
            {"chromosome": "chr2", "position": 200, "refAllele": "CAG", "altAlleles": ["C"],
             "variants": [{"begin": 201, "refAllele": "AG", "altAllele": "-", "transcripts": [tx_mane]}]},
        ]
        out = edt.load_nirvana(self._write(pos))
        self.assertEqual(set(out), {"1:100:G:A", "2:200:CAG:C"})
        a = out["1:100:G:A"]
        self.assertEqual(a["vep_gene"], "GENEA")                       # MANE protein-coding gene, not the lncRNA overlap
        self.assertEqual(a["hgvsp"], "NP_1.1:p.Arg7Gln")                 # parentheses stripped for literature search
        self.assertEqual(a["gnomade_af"], 1e-6)
        self.assertEqual(a["revel"], 0.9)
        self.assertIn("missense_variant", a["any_protein_altering"])


class TestMoi(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(edt.moi_class({"moi": "BIALLELIC, autosomal or pseudoautosomal"}), "AR")
        self.assertEqual(edt.moi_class({"moi": "MONOALLELIC, autosomal or pseudoautosomal, NOT imprinted"}), "AD")
        self.assertEqual(edt.moi_class({"moi": "X-LINKED: hemizygous mutation in males"}), "X")
        self.assertEqual(edt.moi_class({}), "")


if __name__ == "__main__":
    unittest.main()


class TestDiseaseGeneTier(unittest.TestCase):
    """Tier TDG: phenotype-independent, curated disease genes (G2P / ClinGen) with inheritance."""
    def files(self):
        import tempfile
        d = tempfile.mkdtemp()
        g2p = os.path.join(d, "g2p.csv")
        with open(g2p, "w", encoding="utf-8", newline="") as f:
            f.write("g2p id,gene symbol,allelic requirement,confidence\n"
                    "G1,RECG,biallelic_autosomal,definitive\n"
                    "G2,DOMG,monoallelic_autosomal,strong\n"
                    "G3,WEAKG,biallelic_autosomal,limited\n")
        cg = os.path.join(d, "clingen.csv")
        with open(cg, "w", encoding="utf-8", newline="") as f:
            f.write('"CLINGEN GENE DISEASE VALIDITY CURATIONS"\n"+++"\n'
                    '"GENE SYMBOL","GENE ID (HGNC)","DISEASE LABEL","DISEASE ID (MONDO)","MOI","SOP","CLASSIFICATION"\n'
                    '"+++"\n"XG","HGNC:1","x","MONDO:1","XL","SOP10","Moderate"\n'
                    '"DISPUTEDG","HGNC:2","x","MONDO:2","AR","SOP10","Disputed"\n')
        return [g2p, cg]

    def test_loader_levels_and_inheritance(self):
        dg = edt.load_disease_genes(self.files())
        self.assertTrue(dg["RECG"]["rec"] and not dg["RECG"]["dom"])
        self.assertTrue(dg["DOMG"]["dom"] and not dg["DOMG"]["rec"])
        self.assertTrue(dg["XG"]["rec"] and dg["XG"]["dom"])
        self.assertNotIn("WEAKG", dg)
        self.assertNotIn("DISPUTEDG", dg)

    def hit(self, gene, gt, af=0.0, lof=False, revel=None, am=None):
        return {"gene": gene, "gt": gt, "af": af, "lof": lof, "revel": revel, "am": am}

    def test_homozygous_rare_missense_in_recessive_gene(self):
        # the ABAT c.404C>T case: homozygous, gnomAD 1e-6, no ClinVar record, no phenotype given
        dg = edt.load_disease_genes(self.files())
        out = edt.tdg_assign({"k1": self.hit("RECG", "1/1", af=1e-6)}, dg, 0.01)
        self.assertIn("k1", out)

    def test_single_het_in_recessive_gene_is_not_tdg(self):
        dg = edt.load_disease_genes(self.files())
        self.assertEqual(edt.tdg_assign({"k1": self.hit("RECG", "0/1")}, dg, 0.01), {})

    def test_two_hets_in_recessive_gene(self):
        dg = edt.load_disease_genes(self.files())
        out = edt.tdg_assign({"k1": self.hit("RECG", "0/1"), "k2": self.hit("RECG", "0/1", af=0.002)}, dg, 0.01)
        self.assertEqual(set(out), {"k1", "k2"})

    def test_common_variant_never_tdg(self):
        dg = edt.load_disease_genes(self.files())
        self.assertEqual(edt.tdg_assign({"k1": self.hit("RECG", "1/1", af=0.05)}, dg, 0.01), {})

    def test_dominant_needs_very_rare_and_damaging(self):
        dg = edt.load_disease_genes(self.files())
        hits = {"lof": self.hit("DOMG", "0/1", lof=True),
                "am": self.hit("DOMG", "0/1", am=0.9),
                "benign_pred": self.hit("DOMG", "0/1", revel=0.1, am=0.1),
                "too_common": self.hit("DOMG", "0/1", af=5e-4, lof=True)}
        self.assertEqual(set(edt.tdg_assign(hits, dg, 0.01)), {"lof", "am"})

    def test_gene_outside_curated_sets_is_not_tdg(self):
        dg = edt.load_disease_genes(self.files())
        self.assertEqual(edt.tdg_assign({"k1": self.hit("OTHER", "1/1", lof=True)}, dg, 0.01), {})


class TestConstrainedLof(unittest.TestCase):
    def test_tlof_needs_constrained_gene_and_rare(self):
        ann = {"vep_status": "ok", "vep_gene": "C1", "all_genes": "C1",
               "any_protein_altering": "stop_gained", "gnomade_af": "", "gnomadg_af": ""}
        t = edt.tiers_for(None, ann, None, {}, 0.001, 0.01, {"C1": 0.2})[0]
        self.assertIn("TLOF", t)
        t = edt.tiers_for(None, ann, None, {}, 0.001, 0.01, {"C1": 0.9})[0]
        self.assertNotIn("TLOF", t)


class TestAgnosticGenes(unittest.TestCase):
    def test_agnostic_keeps_required_genes_without_network(self):
        import argparse, tempfile
        d = tempfile.mkdtemp()
        a = argparse.Namespace(out=d, keywords=None, hpo=None, amber=False, exclude=None,
                               agnostic=True, require=["GBA1", "GAA"])
        edt.cmd_genes(a)
        rows = edt.read_tsv(os.path.join(d, "genes.tsv"))
        self.assertEqual({r["gene"] for r in rows}, {"GBA1", "GAA"})

    def test_no_phenotype_and_no_flag_refuses(self):
        import argparse, tempfile
        a = argparse.Namespace(out=tempfile.mkdtemp(), keywords=None, hpo=None, amber=False, exclude=None,
                               agnostic=False, require=None)
        with self.assertRaises(SystemExit):
            edt.cmd_genes(a)
