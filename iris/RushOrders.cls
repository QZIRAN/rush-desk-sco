Class Rush.RushOrders Extends %DeepSee.CubeDefinition [ DependsOn = (SC.Data.PurchaseOrder, Rush.State), ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="RushOrders" sourceClass="SC.Data.PurchaseOrder" countMeasureName="%COUNT">
  <dimension name="supplier" type="data">
    <hierarchy name="H1">
      <level name="key" sourceProperty="supplierId"/>
    </hierarchy>
  </dimension>
  <dimension name="scope" type="data">
    <hierarchy name="H1">
      <level name="key" sourceExpression="##class(Rush.State).Population(%source.uid)"/>
    </hierarchy>
  </dimension>
  <dimension name="outcome" type="data">
    <hierarchy name="H1">
      <level name="key" sourceExpression="##class(Rush.State).Outcome(%source.uid)"/>
    </hierarchy>
  </dimension>

  <measure name="onTimePercent" sourceExpression="##class(Rush.State).TimelyPercent(%source.uid)" aggregate="AVG" type="number"/>
</cube>
}

Parameter DOMAIN;

}
