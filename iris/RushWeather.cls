Class Rush.RushWeather Extends %DeepSee.CubeDefinition [ DependsOn = (SC.Data.Location, Rush.State), ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="RushWeather" sourceClass="SC.Data.Location" countMeasureName="%COUNT">
  <dimension name="risk" type="data">
    <hierarchy name="H1">
      <level name="key" sourceExpression="##class(Rush.State).Risk(%source.uid)"/>
    </hierarchy>
  </dimension>
  <dimension name="site" type="data">
    <hierarchy name="H1">
      <level name="key" sourceProperty="uid"/>
    </hierarchy>
  </dimension>
  <measure name="humidity" sourceExpression="##class(Rush.State).RH(%source.uid)" aggregate="SUM" type="number"/>
</cube>
}

Parameter DOMAIN;

}
