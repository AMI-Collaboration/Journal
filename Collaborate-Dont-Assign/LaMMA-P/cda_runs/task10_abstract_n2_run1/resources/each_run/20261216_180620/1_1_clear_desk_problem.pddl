(define (problem clear_desk_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    desk - object
    cup - object
    book - object
    lamp - object
  )
  (:init
    (at robot2 desk)
    (at-location cup desk)
    (at-location book desk)
    (at-location lamp desk)
    (not (inaction robot2)) ; The action requires the robot not to be inaction.
  )
  (:goal
    (and
      (not (at-location cup desk))
      (not (at-location book desk))
      (not (at-location lamp desk))
    )
  )
)